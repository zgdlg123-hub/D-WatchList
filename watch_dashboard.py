import datetime
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
import urllib.request
import core_v98 as v98
import v13_engines as v13
POOL_FILE = "stock_pool.json"
HOLDINGS_FILE = "holdings.json"
LEDGER_FILE = "trade_ledger.json"
OCR_RESULT_FILE = "ocr_last_result.json"
DIAG_REQ_FILE = "diag_req.json"
HTML_OUT = "docs/index.html"
DATA_OUT = "docs/data.json"
CHARTS_OUT = "docs/charts.json"
GITHUB_REPO = os.environ.get("GITHUB_REPOSITORY", "").strip()
EVENT_NAME = os.environ.get("GITHUB_EVENT_NAME", "manual").strip()
RUN_MODE = os.environ.get("RUN_MODE", "watch_only").strip()
CLEAR_OLD_AUTO = v98.env_flag("CLEAR_OLD_AUTO", False)
HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
  <title>V17.4 极简执行驾驶舱 · 评价零打架 · 未验/不符进待清 · 卖7/卖10·T+5</title>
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
    .wrap { max-width: 1680px; margin: 0 auto; background: #fff; border-radius: 14px; padding: 14px; box-shadow: 0 2px 12px rgba(0,0,0,0.06); }
    .top { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 8px; }
    h1 { font-size: 18px; margin: 0; letter-spacing: -0.2px; }
    .meta { font-size: 12px; color: #64748b; line-height: 1.5; }
    /* 四层全链路数据时效雷达（停盘全时段免过期） */
    .fresh-bar { display: grid; grid-template-columns: repeat(4, 1fr); gap: 6px; margin-bottom: 8px; }
    @media (max-width: 720px) { .fresh-bar { grid-template-columns: repeat(2, 1fr); } }
    .fr-chip { display: flex; align-items: center; justify-content: space-between; gap: 6px; padding: 7px 9px; border-radius: 9px; border: 1px solid #cbd5e1; background: #f8fafc; color: #1e293b; font-size: 11.8px; font-weight: 600; cursor: pointer; transition: all .15s; text-align: left; }
    .fr-chip:active { transform: scale(0.98); }
    .fr-chip.ok { background: #f0fdf4; border-color: #86efac; color: #166534; }
    .fr-chip.warn { background: #fffbeb; border-color: #fcd34d; color: #92400e; }
    .fr-chip.danger { background: #fef2f2; border-color: #fca5a5; color: #991b1b; }
    .fr-chip.busy { background: #eff6ff; border-color: #93c5fd; color: #1d4ed8; }
    .fr-chip .fr-act { font-size: 10.5px; font-weight: 800; padding: 2px 6px; border-radius: 999px; background: rgba(255,255,255,0.85); border: 1px solid rgba(15,23,42,0.1); white-space: nowrap; flex-shrink: 0; }
    /* V14.1 大盘20日线多空总闸 + 全主板真实广度横幅 */
    .breadth-bar { display: none; padding: 8px 11px; border-radius: 9px; font-size: 12px; font-weight: 700; margin-bottom: 8px; line-height: 1.55; border: 1px solid #e2e8f0; }
    .breadth-bar.show { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 6px; }
    .breadth-bar.warm { background: #f0fdf4; border-color: #22c55e; color: #166534; border-width: 2px; }
    .breadth-bar.diverge { background: #fef2f2; border-color: #ef4444; color: #991b1b; border-width: 2px; }
    .breadth-bar.freeze { background: #fffbeb; border-color: #f59e0b; color: #92400e; border-width: 2px; }
    /* 老王行情中枢总闸面板 */
    .hub-bar { display: none; border-radius: 11px; padding: 9px 11px; margin-bottom: 9px; background: #0f172a; color: #e2e8f0; border: 1px solid #334155; font-size: 12px; line-height: 1.55; }
    .hub-bar.show { display: block; }
    .hub-bar.retreat { border: 2px solid #ef4444; background: linear-gradient(135deg, #2b1015, #0f172a); }
    .hub-bar.warm { border-color: #22c55e; background: linear-gradient(135deg, #0b2419, #0f172a); }
    .hub-bar.diverge { border-color: #f59e0b; background: linear-gradient(135deg, #271c0a, #0f172a); }
    .hub-top { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 6px; margin-bottom: 6px; }
    .hub-title { font-size: 12.6px; font-weight: 800; color: #facc15; display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
    .hub-ts { font-size: 11px; color: #94a3b8; }
    .hub-macro { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 6px; }
    .hm-chip { background: rgba(30,41,59,0.88); border: 1px solid #334155; border-radius: 7px; padding: 3px 8px; font-size: 11.5px; color: #f1f5f9; }
    .hm-chip b.red { color: #f87171; }
    .hm-chip b.grn { color: #4ade80; }
    .hm-chip b.ylw { color: #facc15; }
    .hub-sec-row { display: flex; flex-wrap: wrap; gap: 4px; align-items: center; margin-top: 4px; font-size: 11.2px; }
    .hub-lbl { color: #94a3b8; font-weight: 700; margin-right: 2px; }
    .sec-tag { display: inline-block; padding: 1px 6px; border-radius: 5px; font-size: 11px; font-weight: 700; }
    .sec-tag.in { background: rgba(22,163,74,0.22); color: #86efac; border: 1px solid rgba(74,222,128,0.38); }
    .sec-tag.out { background: rgba(220,38,38,0.22); color: #fca5a5; border: 1px solid rgba(248,113,113,0.38); }
    .sec-tag.hot { background: rgba(217,119,6,0.24); color: #fde68a; border: 1px solid rgba(251,191,36,0.42); }
    .sec-tag.nuke { background: rgba(220,38,38,0.38); color: #fecaca; border: 1px solid #ef4444; }
    .sec-tag.us-up { background: rgba(56,189,248,0.22); color: #bae6fd; border: 1px solid rgba(56,189,248,0.45); }
    .sec-tag.us-dn { background: rgba(220,38,38,0.30); color: #fecaca; border: 1px solid rgba(248,113,113,0.5); }
    .hub-empty-tip { font-size: 11.5px; color: #94a3b8; display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 6px; }
    /* 9:25 集合竞价一锤定音面板 */
    .auction-bar { display: none; border-radius: 11px; padding: 10px 12px; margin-bottom: 10px; background: #fffbeb; border: 2px solid #f59e0b; color: #78350f; font-size: 12px; line-height: 1.55; }
    .auction-bar.show { display: block; }
    .auc-hd { display: flex; justify-content: space-between; align-items: center; gap: 8px; font-size: 13px; font-weight: 800; color: #92400e; margin-bottom: 6px; flex-wrap: wrap; }
    .auc-item { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 6px; padding: 6px 8px; background: #fff; border: 1px solid #fde68a; border-radius: 8px; margin-top: 5px; }
    .auc-item.danger { border-color: #fca5a5; background: #fef2f2; color: #991b1b; }
    .auc-item.good { border-color: #86efac; background: #f0fdf4; color: #166534; }
    .toolbar { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 10px; }
    .btn { border: none; border-radius: 8px; padding: 8px 10px; font-size: 12.5px; font-weight: 600; cursor: pointer; display: inline-flex; align-items: center; gap: 4px; text-decoration: none; }
    .btn-purple { background: #7c3aed; color: #fff; }
    .btn-primary { background: #2563eb; color: #fff; }
    .btn-amber { background: #d97706; color: #fff; }
    .btn-green { background: #059669; color: #fff; }
    .btn-teal { background: #0d9488; color: #fff; }
    .btn-red { background: #dc2626; color: #fff; }
    .btn-dark { background: #0f172a; color: #facc15; }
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
    /* V14.1 双梯队 + 蓄势预备池标签栏 */
    .view-tabs { display: flex; gap: 6px; margin-bottom: 10px; flex-wrap: wrap; }
    .vtab { border: 1px solid #cbd5e1; background: #f8fafc; color: #475569; border-radius: 999px; padding: 6px 11px; font-size: 12px; font-weight: 600; cursor: pointer; }
    .vtab.active { background: #0f172a; color: #ffd60a; border-color: #0f172a; }
    .vtab-gold { border-color: #eab308; background: #fefce8; color: #854d0e; }
    .vtab-gold.active { background: #854d0e; color: #fef08a; border-color: #854d0e; }
    .vtab-hold { border-color: #0284c7; background: #f0f9ff; color: #0369a1; }
    .vtab-hold.active { background: #0369a1; color: #fff; border-color: #0369a1; }
    .vtab-box { border-color: #16a34a; background: #f0fdf4; color: #166534; }
    .vtab-box.active { background: #15803d; color: #fff; border-color: #15803d; }
    .vtab-gap { border-color: #f97316; background: #fff7ed; color: #9a3412; }
    .vtab-gap.active { background: #ea580c; color: #fff; border-color: #ea580c; }
    .vtab-dragon { border-color: #f43f5e; background: #fff1f2; color: #be123c; }
    .vtab-dragon.active { background: #e11d48; color: #fff; border-color: #e11d48; }
    .vtab-kw { border-color: #8b5cf6; background: #f5f3ff; color: #6d28d9; }
    .vtab-kw.active { background: #7c3aed; color: #fff; border-color: #7c3aed; }
    .vtab-qi { border-color: #a855f7; background: #faf5ff; color: #7e22ce; }
    .vtab-qi.active { background: #9333ea; color: #fff; border-color: #9333ea; }
    .vtab-diqi { border-color: #f59e0b; background: #fffbeb; color: #b45309; }
    .vtab-diqi.active { background: #d97706; color: #fff; border-color: #d97706; }
    .vtab-prep { border-color: #6366f1; background: #eef2ff; color: #3730a3; }
    .vtab-prep.active { background: #4338ca; color: #fff; border-color: #4338ca; }
    .vtab-smart { border-color: #2563eb; background: #eff6ff; color: #1d4ed8; }
    .vtab-smart.active { background: linear-gradient(135deg, #2563eb, #7c3aed); color: #fff; border-color: #2563eb; }
    .vtab-kick { border-color: #fca5a5; background: #fef2f2; color: #b91c1c; }
    .vtab-kick.active { background: #dc2626; color: #fff; border-color: #dc2626; }
    .sell-close-box { margin-top: 12px; padding: 11px 12px; border-radius: 10px; background: #fff7ed; border: 1.5px solid #fdba74; }
    .sell-close-hd { font-size: 13px; font-weight: 800; color: #9a3412; margin-bottom: 6px; display: flex; justify-content: space-between; align-items: center; }
    .sell-pnl-prev { font-size: 12px; font-weight: 800; padding: 4px 8px; border-radius: 6px; background: #fff; border: 1px solid #fed7aa; margin-bottom: 8px; color: #334155; }
    .vtab { touch-action: manipulation; user-select: none; -webkit-user-select: none; }
    .vtab-hint { font-size: 11px; color: #64748b; margin: -4px 0 8px 2px; line-height: 1.4; }
    .btn-to-watch { background: #059669; color: #fff; }
    .cs-fr-btn.accent { background: linear-gradient(135deg, #2563eb, #7c3aed); color: #fff; border-color: #60a5fa; }
    .cs-fr-btn.calc-now { background: linear-gradient(135deg, #f59e0b, #ea580c); color: #fff; border-color: #fde68a; box-shadow: 0 2px 10px rgba(245,158,11,0.38); }
    .cs-fr-btn.ok-watch { background: rgba(22,163,74,0.25); color: #86efac; border-color: #22c55e; }
    .stk-sc.pending { background: #1d4ed8; color: #dbeafe; font-size: 10px; }
    .diag-add-pill { border: 1px dashed #38bdf8; background: rgba(14,165,233,0.16); color: #7dd3fc; border-radius: 999px; padding: 4px 10px; font-size: 11.8px; font-weight: 800; cursor: pointer; }
    .diag-add-pill:active { background: #0284c7; color: #fff; }
    .ocr-preview-box { display: none; margin-top: 8px; padding: 8px; background: #fff; border: 1px solid #bfdbfe; border-radius: 9px; align-items: center; gap: 10px; text-align: left; }
    .ocr-preview-box.show { display: flex; }
    .ocr-preview-img { width: 52px; height: 52px; object-fit: cover; border-radius: 6px; border: 1px solid #cbd5e1; flex-shrink: 0; }
    .ocr-preview-meta { font-size: 12px; color: #1e293b; line-height: 1.45; min-width: 0; flex: 1; }
    /* 全局顶部固定悬浮刷新进度与完成提醒条 */
    .global-refresh-bar { display: none; position: sticky; top: 0; z-index: 260; margin: -10px -10px 10px -10px; padding: 10px 14px; font-size: 13px; font-weight: 700; line-height: 1.45; box-shadow: 0 4px 14px rgba(15,23,42,0.18); align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; }
    .global-refresh-bar.show { display: flex; }
    .global-refresh-bar.busy { background: linear-gradient(90deg, #1d4ed8, #2563eb); color: #fff; }
    .global-refresh-bar.fast { background: linear-gradient(90deg, #6d28d9, #2563eb); color: #fff; }
    .global-refresh-bar.done { background: linear-gradient(90deg, #15803d, #059669); color: #fff; }
    .global-refresh-bar.err { background: linear-gradient(90deg, #b91c1c, #dc2626); color: #fff; }
    .grb-btns { display: flex; gap: 6px; align-items: center; flex-shrink: 0; }
    .grb-btn { border: 1px solid rgba(255,255,255,0.45); background: rgba(255,255,255,0.18); color: #fff; border-radius: 6px; padding: 4px 8px; font-size: 11.5px; font-weight: 700; cursor: pointer; }
    /* 主列表表格（彻底修复小屏sticky第一列过宽导致无法右滑的Bug，精简为6列减少滑动） */
    .table-box { overflow-x: auto; -webkit-overflow-scrolling: touch; touch-action: pan-x pan-y; overscroll-behavior-x: contain; border: 1px solid #e2e8f0; border-radius: 10px; position: relative; }
    table { width: 100%; border-collapse: collapse; min-width: 640px; font-size: 12.2px; }
    th, td { padding: 8px 6px; text-align: center; border-bottom: 1px solid #eef0f3; white-space: nowrap; vertical-align: middle; }
    th { background: #f1f5f9; font-weight: 700; color: #334155; position: sticky; top: 0; }
    th.col-lw { background: #eef2ff; color: #3730a3; }
    th.col-v98 { background: #fdf4ff; color: #7e22ce; }
    th.col-buy { background: #ecfdf5; color: #166534; }
    th.col-sell { background: #fff7ed; color: #9a3412; }
    td:first-child, th:first-child { position: sticky; left: 0; z-index: 2; text-align: left; padding-left: 8px; padding-right: 6px; width: 164px; min-width: 148px; max-width: 176px; box-shadow: 3px 0 6px rgba(15,23,42,0.06); }
    th:first-child { background: #f1f5f9; z-index: 3; }
    .stk-cell { display: flex; align-items: flex-start; gap: 6px; }
    .stk-chk { width: 15px; height: 15px; margin: 3px 0 0 0; accent-color: #dc2626; cursor: pointer; flex-shrink: 0; }
    .stk-link { cursor: pointer; min-width: 0; flex: 1; white-space: normal; }
    .stk-row1 { display: flex; align-items: center; gap: 5px; line-height: 1.25; flex-wrap: nowrap; }
    .stk-sc { display: inline-flex; align-items: center; justify-content: center; min-width: 24px; padding: 1px 5px; border-radius: 5px; font-size: 11px; font-weight: 900; background: #0f172a; color: #ffd60a; flex-shrink: 0; line-height: 1.25; }
    .stk-sc.s90 { background: linear-gradient(135deg, #b45309, #dc2626); color: #fef08a; box-shadow: 0 1px 4px rgba(220,38,38,0.28); }
    .stk-sc.low { background: #e2e8f0; color: #64748b; }
    .stk-row1 .name { display: block; font-size: 13.4px; font-weight: 800; color: #0f172a; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; min-width: 0; flex: 1; }
    .stk-row2 { font-size: 10.8px; color: #64748b; margin-top: 2px; line-height: 1.25; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .stk-row3 { display: flex; flex-wrap: wrap; align-items: center; gap: 3px; margin-top: 4px; }
    .tag-chip { display: inline-flex; align-items: center; font-size: 10px; font-weight: 700; line-height: 1.2; padding: 1.5px 5px; border-radius: 4px; white-space: nowrap; margin: 0; letter-spacing: 0; }
    .tag-chip.gold { background: #fef3c7; color: #92400e; border: 1px solid #f59e0b; }
    .tag-chip.rose { background: #ffe4e6; color: #be123c; border: 1px solid #fda4af; }
    .tag-chip.green { background: #dcfce7; color: #166534; border: 1px solid #86efac; }
    .tag-chip.red { background: #fee2e2; color: #b91c1c; border: 1px solid #fca5a5; }
    .tag-chip.dark-red { background: #991b1b; color: #fef08a; border: 1px solid #dc2626; }
    .tag-chip.blue { background: #dbeafe; color: #1d4ed8; border: 1px solid #93c5fd; }
    .tag-chip.teal { background: #ccfbf1; color: #0f766e; border: 1px solid #5eead4; }
    .tag-chip.orange { background: #ffedd5; color: #9a3412; border: 1px solid #fdba74; }
    .sig-line { display: block; font-size: 11px; color: #475569; font-weight: 700; margin-bottom: 3px; white-space: nowrap; }
    .sig-line.hit { color: #6d28d9; }
    .sig-line.bad { color: #b91c1c; }
    .px-main { font-size: 13.4px; font-weight: 800; color: #0f172a; }
    .px-sub { font-size: 11px; font-weight: 700; margin-left: 4px; }
    .zone-act-pill { display: inline-flex; align-items: center; gap: 3px; padding: 2.5px 8px; border-radius: 6px; font-size: 11.4px; font-weight: 800; line-height: 1.25; margin-bottom: 3px; border: 1px solid transparent; }
    .zone-act-pill.buy { background: #16a34a; color: #fff; border-color: #15803d; box-shadow: 0 1px 4px rgba(22,163,74,0.28); }
    .zone-act-pill.wait { background: #eff6ff; color: #1d4ed8; border-color: #93c5fd; }
    .zone-act-pill.warn { background: #fffbeb; color: #b45309; border-color: #fcd34d; }
    .zone-act-pill.sell { background: #ea580c; color: #fff; border-color: #c2410c; }
    .zone-act-pill.stop { background: #dc2626; color: #fff; border-color: #b91c1c; }
    .zone-act-pill.hold { background: #dbeafe; color: #1e40af; border-color: #60a5fa; }
    .zone-sub-sig { font-size: 11px; color: #334155; font-weight: 700; margin-bottom: 2px; }
    .lw-stack { font-size: 11.2px; line-height: 1.42; text-align: left; display: inline-block; }
    .lw-sum-row { border-top: 1px dashed #cbd5e1; margin-top: 2px; padding-top: 2px; font-weight: 800; }
    .act-grid { display: grid; grid-template-columns: repeat(2, auto); gap: 4px; justify-content: center; }
    .act-grid .btn-mini { padding: 4px 6px; font-size: 11px; }
    @media (max-width: 640px) {
      body { padding: 6px; }
      .wrap { padding: 10px 8px; }
      table { min-width: 590px; font-size: 11.6px; }
      th, td { padding: 7px 4px; }
      td:first-child, th:first-child { width: 132px; min-width: 124px; max-width: 140px; padding-left: 6px; padding-right: 4px; }
      .stk-sc { font-size: 10.2px; min-width: 21px; padding: 1px 4px; }
      .stk-row1 .name { font-size: 12.4px; }
      .stk-row2 { font-size: 10px; }
      .tag-chip { font-size: 9.5px; padding: 1px 4px; }
    }
    .top-pill { display: inline-block; font-size: 10px; font-weight: 800; padding: 1px 5px; border-radius: 4px; background: #fef08a; color: #854d0e; border: 1px solid #eab308; margin-left: 4px; vertical-align: middle; }
    .dragon-pill { display: inline-block; font-size: 10px; font-weight: 800; padding: 1px 5px; border-radius: 4px; background: #ffe4e6; color: #be123c; border: 1px solid #fb7185; margin-left: 4px; vertical-align: middle; }
    .t1-pill { display: inline-block; font-size: 10px; font-weight: 800; padding: 1px 5px; border-radius: 4px; background: #0f766e; color: #ccfbf1; border: 1px solid #14b8a6; margin-left: 4px; vertical-align: middle; }
    .safe-pill { display: inline-block; font-size: 10px; font-weight: 800; padding: 1px 5px; border-radius: 4px; background: #dcfce7; color: #166534; border: 1px solid #86efac; margin-left: 4px; vertical-align: middle; }
    .safe-pill.mid { background: #e0f2fe; color: #075985; border-color: #7dd3fc; }
    .safe-pill.thin { background: #fef3c7; color: #92400e; border-color: #fcd34d; }
    .hold-pill { display: inline-block; font-size: 10px; font-weight: 800; padding: 1px 5px; border-radius: 4px; background: #dbeafe; color: #1d4ed8; border: 1px solid #60a5fa; margin-left: 4px; vertical-align: middle; }
    .hold-pill.danger { background: #fee2e2; color: #b91c1c; border-color: #ef4444; }
    .hold-pill.profit { background: #fef9c3; color: #854d0e; border-color: #eab308; }
    .loss-pill { display: inline-block; font-size: 10px; font-weight: 800; padding: 1px 4px; border-radius: 4px; background: #fef2f2; color: #b91c1c; border: 1px solid #fca5a5; margin-left: 3px; vertical-align: middle; }
    /* 主线顺风 / 板块失血 / 热榜 / 美股 / 公告雷 / 正面催化 徽章 */
    .hub-pill { display: inline-block; font-size: 10px; font-weight: 800; padding: 1px 5px; border-radius: 4px; margin-left: 3px; vertical-align: middle; }
    .hub-pill.wind { background: #dcfce7; color: #15803d; border: 1px solid #4ade80; }
    .hub-pill.bleed { background: #fee2e2; color: #b91c1c; border: 1px solid #f87171; }
    .hub-pill.hot-up { background: #fef3c7; color: #92400e; border: 1px solid #f59e0b; }
    .hub-pill.hot-over { background: #ffedd5; color: #9a3412; border: 1px solid #fb923c; }
    .hub-pill.hot-nuke { background: #fecaca; color: #7f1d1d; border: 1px solid #dc2626; }
    .hub-pill.us-up { background: #e0f2fe; color: #0369a1; border: 1px solid #38bdf8; }
    .hub-pill.us-dn { background: #fee2e2; color: #991b1b; border: 1px solid #ef4444; }
    .hub-pill.ann-mine { background: #7f1d1d; color: #fef08a; border: 1px solid #dc2626; }
    .hub-pill.ann-pos { background: #dbeafe; color: #1d4ed8; border: 1px solid #60a5fa; }
    .eng-mini { display: inline-block; font-size: 10px; font-weight: 700; padding: 1px 5px; border-radius: 4px; margin-right: 3px; border: 1px solid #cbd5e1; background: #f8fafc; color: #334155; }
    .eng-mini.box { background: #dcfce7; color: #166534; border-color: #4ade80; }
    .eng-mini.gap { background: #ffedd5; color: #9a3412; border-color: #fb923c; }
    .eng-mini.dragon { background: #ffe4e6; color: #be123c; border-color: #fda4af; }
    .eng-mini.kw { background: #f3e8ff; color: #6d28d9; border-color: #d8b4fe; }
    .eng-mini.lowqi { background: #f3e8ff; color: #7e22ce; border-color: #c084fc; }
    .eng-mini.diqi { background: #fef3c7; color: #b45309; border-color: #fbbf24; }
    .eng-mini.prep { background: #e0e7ff; color: #3730a3; border-color: #818cf8; }
    /* 四色区间单元格样式 */
    .z-pill { display: inline-block; padding: 2px 6px; border-radius: 5px; font-size: 11.5px; font-weight: 700; }
    .z-buy { background: #dcfce7; color: #166534; border: 1px solid #86efac; }
    .z-sell { background: #ffedd5; color: #9a3412; border: 1px solid #fdba74; }
    .z-prep { background: #e0e7ff; color: #3730a3; border: 1px solid #818cf8; }
    .z-stop { display: block; font-size: 11px; color: #b91c1c; font-weight: 700; margin-top: 2px; }
    .z-loc { display: inline-block; padding: 2px 6px; border-radius: 5px; font-size: 11.5px; font-weight: 800; }
    .z-loc.in-buy { background: #16a34a; color: #fff; }
    .z-loc.in-hold { background: #dbeafe; color: #1d4ed8; }
    .z-loc.in-sell { background: #ea580c; color: #fff; }
    .z-loc.in-stop { background: #dc2626; color: #fff; }
    .score-pill { display: inline-block; font-size: 11px; font-weight: 800; padding: 2px 6px; border-radius: 6px; background: #0f172a; color: #ffd60a; }
    .score-pill.low { background: #e2e8f0; color: #64748b; }
    .lw-age { display: inline-block; font-size: 10.5px; margin-top: 2px; padding: 1px 5px; border-radius: 4px; cursor: pointer; text-decoration: underline; }
    .lw-age.ok { color: #0f766e; background: #f0fdfa; }
    .lw-age.warn { color: #b45309; background: #fffbeb; font-weight: 700; }
    .lw-age.exp { color: #b91c1c; background: #fef2f2; font-weight: 800; }
    tr.row-box td { background: #e6faec; }
    tr.row-gap td { background: #fff4e5; }
    tr.row-dragon td { background: #fff1f2; }
    tr.row-green td { background: #ecfdf5; }
    tr.row-prep td { background: #f5f7ff; }
    tr.row-orange td { background: #fff7ed; }
    tr.row-yellow td { background: #fef9db; }
    tr.row-blue td { background: #eff6ff; }
    tr.row-manual td { background: #f8fafc; }
    tr.row-red td { background: #fdeaea; }
    tr.row-normal td { background: #ffffff; }
    .name { font-weight: 700; color: #0f172a; }
    .code { font-size: 11px; color: #64748b; display: block; }
    .tag { font-size: 11px; color: #7e22ce; font-weight: 700; display: block; }
    .sub { font-size: 11px; color: #64748b; display: block; max-width: 270px; overflow: hidden; text-overflow: ellipsis; }
    .up { color: #dc2626; font-weight: 600; }
    .down { color: #16a34a; font-weight: 600; }
    .badge { display: inline-block; padding: 3px 8px; border-radius: 999px; font-size: 12px; font-weight: 700; background: rgba(255,255,255,0.92); }
    .foot { margin-top: 10px; font-size: 11px; color: #94a3b8; text-align: right; line-height: 1.6; }
    /* 二级功能弹窗（彻底剔除vh单位与触控穿透，杜绝安卓软键盘弹起时重排导致输入框打架失焦） */
    .modal-bg { display: none; position: fixed; top: 0; left: 0; right: 0; bottom: 0; background: rgba(15,23,42,0.72); z-index: 300; align-items: flex-start; justify-content: center; padding: 16px 12px; overflow-y: auto; -webkit-overflow-scrolling: touch; overscroll-behavior: contain; }
    .modal-bg.show { display: flex; }
    .modal { background: #fff; border-radius: 14px; padding: 15px 16px; width: 100%; max-width: 460px; box-shadow: 0 12px 32px rgba(0,0,0,0.34); max-height: calc(100% - 24px); overflow-y: auto; position: relative; z-index: 301; }
    .modal-hd-row { display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 8px; }
    .modal-hd-row h3 { margin: 0; font-size: 16px; }
    .modal-x-btn { border: 1px solid #cbd5e1; background: #f1f5f9; color: #334155; border-radius: 8px; padding: 4px 10px; font-size: 13px; font-weight: 800; cursor: pointer; }
    .modal h3 { margin: 0 0 8px 0; font-size: 16px; }
    .modal p { margin: 0 0 10px 0; font-size: 12px; color: #64748b; line-height: 1.5; }
    .modal label.fld-lbl { display: block; font-size: 12px; font-weight: 700; color: #334155; margin-bottom: 4px; }
    .modal textarea, .modal input[type="text"], .modal input[type="number"], .modal input[type="password"] { width: 100%; padding: 10px 11px; border: 1.5px solid #cbd5e1; border-radius: 8px; font-size: 16px; margin-bottom: 10px; -webkit-user-select: text; user-select: text; touch-action: manipulation; background: #fff; color: #0f172a; -webkit-appearance: none; }
    .modal textarea:focus, .modal input:focus { outline: none; border-color: #2563eb; box-shadow: 0 0 0 3px rgba(37,99,235,0.16); }
    .chk-row { display: flex; align-items: center; gap: 8px; padding: 7px 4px; font-size: 13px; border-bottom: 1px solid #f1f5f9; }
    .chk-row input { width: 18px; height: 18px; flex-shrink: 0; }
    .chk-sub { padding-left: 26px; font-size: 12px; color: #475569; background: #f8fafc; }
    .eng-group-hd { font-size: 12px; font-weight: 800; color: #1e293b; background: #f1f5f9; padding: 5px 8px; border-radius: 6px; margin: 8px 0 4px 0; }
    .modal-actions { display: flex; justify-content: flex-end; gap: 8px; margin-top: 12px; flex-wrap: wrap; }
    .test-box { font-size: 12px; padding: 8px 10px; border-radius: 8px; background: #f8fafc; border: 1px solid #e2e8f0; margin-bottom: 8px; display: none; line-height: 1.5; }
    /* 黑曜石 3 秒交易驾驶舱 */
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
    .hero-box { border-radius: 13px; padding: 13px 14px; margin-bottom: 10px; border: 1px solid rgba(255,255,255,0.1); position: relative; overflow: hidden; }
    .hero-buy { background: linear-gradient(135deg, rgba(22,163,74,0.24), rgba(15,23,42,0.92)); border-color: rgba(74,222,128,0.45); }
    .hero-dragon { background: linear-gradient(135deg, rgba(225,29,72,0.28), rgba(15,23,42,0.92)); border-color: rgba(251,113,133,0.55); }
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
    .ruler-card { background: #0f1624; border: 1px solid #26344d; border-radius: 12px; padding: 9px 11px; margin-bottom: 10px; }
    .ruler-hd { display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px; font-size: 12px; font-weight: 800; color: #f8fafc; gap: 6px; flex-wrap: wrap; }
    .ruler-stage { font-size: 10.8px; font-weight: 700; padding: 2px 7px; border-radius: 999px; background: #1e293b; color: #38bdf8; }
    .ruler-wrap { position: relative; padding: 21px 4px 6px 4px; }
    .ruler-track { position: relative; height: 10px; border-radius: 999px; background: #1e293b; overflow: visible; }
    .ruler-seg { position: absolute; top: 0; height: 10px; }
    .ruler-tick { position: absolute; top: -4px; width: 2px; height: 18px; background: rgba(226,232,240,0.5); transform: translateX(-50%); }
    .ruler-dot { position: absolute; top: 50%; width: 15px; height: 15px; border-radius: 50%; background: #fff; border: 3px solid #facc15; box-shadow: 0 0 10px rgba(250,204,21,0.9); transform: translate(-50%, -50%); z-index: 4; }
    .ruler-dot-lbl { position: absolute; top: -22px; transform: translateX(-50%); font-size: 10.5px; font-weight: 800; color: #0f172a; background: #facc15; padding: 1px 6px; border-radius: 5px; white-space: nowrap; z-index: 5; }
    .ruler-labels { display: grid; grid-template-columns: repeat(4, 1fr); gap: 6px; margin-top: 8px; }
    @media (max-width: 560px) { .ruler-labels { grid-template-columns: repeat(2, 1fr); } }
    .rl-item { background: #141d2e; border: 1px solid #1f2b42; border-radius: 8px; padding: 5px 6px; text-align: center; }
    .rl-item.active-zone { border-color: #facc15; box-shadow: 0 0 0 1px rgba(250,204,21,0.5); background: #192438; }
    .rl-item .k { font-size: 10.2px; color: #94a3b8; font-weight: 700; }
    .rl-item .v { font-size: 12.2px; font-weight: 800; margin-top: 2px; }
    .rl-item .d { font-size: 10px; margin-top: 1px; font-weight: 600; color: #cbd5e1; }
    .ruler-kpi { display: grid; grid-template-columns: repeat(3, 1fr); gap: 6px; margin-top: 7px; padding-top: 7px; border-top: 1px dashed #24324a; }
    .rk-pill { background: #0b111e; border: 1px solid #1e293b; border-radius: 7px; padding: 5px; text-align: center; }
    .rk-pill .k { font-size: 10px; color: #94a3b8; }
    .rk-pill .v { font-size: 11.8px; font-weight: 800; margin-top: 1px; }
    .manual-card { background: #0f1624; border: 1px solid #26344d; border-radius: 13px; padding: 12px 13px; margin-bottom: 10px; }
    .manual-hd { display: flex; justify-content: space-between; align-items: center; gap: 6px; margin-bottom: 9px; font-size: 13px; font-weight: 800; color: #facc15; flex-wrap: wrap; }
    .manual-grid { display: grid; grid-template-columns: repeat(2, 1fr); gap: 8px; }
    @media (max-width: 600px) { .manual-grid { grid-template-columns: 1fr; } }
    .m-sec { background: #141d2e; border: 1px solid #1f2b42; border-radius: 9px; padding: 9px 10px; font-size: 12.2px; line-height: 1.6; color: #e2e8f0; }
    .m-sec.sec-why { border-left: 3px solid #38bdf8; }
    .m-sec.sec-risk { border-left: 3px solid #ef4444; }
    .m-sec .mt { font-size: 11.5px; font-weight: 800; margin-bottom: 4px; color: #f8fafc; }
    .t-grid { display: grid; grid-template-columns: repeat(2, 1fr); gap: 8px; margin-top: 9px; padding-top: 9px; border-top: 1px dashed #2b3b55; }
    @media (max-width: 600px) { .t-grid { grid-template-columns: 1fr; } }
    .t-box { border-radius: 9px; padding: 9px 10px; font-size: 12px; line-height: 1.6; }
    .t-box-pos { background: rgba(22,163,74,0.14); border: 1px solid rgba(74,222,128,0.4); }
    .t-box-rev { background: rgba(234,88,12,0.14); border: 1px solid rgba(251,146,60,0.4); }
    .t-box .tt { font-weight: 800; font-size: 12.2px; margin-bottom: 4px; }
    .act-card { background: #0f1624; border: 1px solid #1e293b; border-left: 4px solid #38bdf8; border-radius: 12px; padding: 11px 13px; margin-bottom: 10px; }
    .act-card.hold-danger { border-left-color: #ef4444; background: linear-gradient(135deg, rgba(127,29,29,0.35), #0f1624); }
    .act-card.hold-profit { border-left-color: #facc15; background: linear-gradient(135deg, rgba(113,63,18,0.32), #0f1624); }
    .act-hd { display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 7px; font-size: 13px; font-weight: 800; color: #f8fafc; flex-wrap: wrap; }
    .act-steps { margin: 0; padding-left: 17px; font-size: 12.5px; line-height: 1.65; color: #e2e8f0; }
    .act-steps li { margin-bottom: 4px; }
    .cond-box { margin-top: 8px; background: #090e1a; border: 1px dashed #334155; border-radius: 9px; padding: 8px 10px; font-size: 12px; line-height: 1.6; color: #cbd5e1; }
    .intel-grid { display: grid; grid-template-columns: repeat(2, 1fr); gap: 8px; margin-bottom: 10px; }
    .ig-card { background: #0f1624; border: 1px solid #1e293b; border-radius: 11px; padding: 10px 11px; }
    .ig-t { font-size: 11.5px; font-weight: 800; color: #94a3b8; margin-bottom: 5px; display: flex; justify-content: space-between; align-items: center; gap: 4px; }
    .ig-main { font-size: 12.8px; font-weight: 700; color: #f8fafc; line-height: 1.5; }
    .ig-sub { font-size: 11.8px; color: #cbd5e1; line-height: 1.55; margin-top: 3px; }
    @media (max-width: 560px) { .intel-grid { grid-template-columns: 1fr; } }
    .fold-box { background: #0f1624; border: 1px solid #1e293b; border-radius: 11px; margin-bottom: 10px; overflow: hidden; }
    .fold-box summary { list-style: none; padding: 10px 12px; font-size: 12.8px; font-weight: 800; color: #cbd5e1; cursor: pointer; display: flex; justify-content: space-between; align-items: center; user-select: none; }
    .fold-box summary::-webkit-details-marker { display: none; }
    .fold-box[open] summary { border-bottom: 1px solid #1e293b; color: #facc15; }
    .fold-body { padding: 10px 12px; font-size: 12.5px; line-height: 1.65; color: #e2e8f0; }
    .b-good { color: #4ade80; font-weight: 700; }
    .b-warn { color: #fbbf24; font-weight: 700; }
    .b-bad { color: #f87171; font-weight: 700; }
    .b-hi { color: #38bdf8; font-weight: 700; }
    .intel-bar { display: flex; flex-wrap: wrap; gap: 7px; margin-top: 6px; }
    .intel-btn { background: #162033; color: #e2e8f0; border: 1px solid #2b3b55; border-radius: 8px; padding: 7px 11px; font-size: 12px; font-weight: 700; text-decoration: none; display: inline-flex; align-items: center; gap: 4px; cursor: pointer; }
    .intel-btn:hover { background: #24324a; }
    .intel-alert { background: #3b1319; border: 1px solid #991b1b; color: #fecaca; border-radius: 9px; padding: 8px 11px; font-size: 12.5px; line-height: 1.55; margin-bottom: 10px; }
    /* 诊断 + 2×2 紧致四联图合一布局 */
    .charts-grid-2x2 { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; margin-bottom: 10px; }
    .pane-box { background: #0e131d; border: 1px solid #1f2937; border-radius: 10px; padding: 6px 8px; min-width: 0; display: flex; flex-direction: column; }
    .pane-txt { font-size: 11px; line-height: 1.38; margin-bottom: 3px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .pane-bot { font-size: 10.5px; line-height: 1.35; margin-top: 3px; padding-top: 3px; border-top: 1px dashed #253046; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .c-main { height: 185px; width: 100%; }
    .c-rad { height: 185px; width: 100%; }
    .c-sub { height: 135px; width: 100%; }
    .c-lights { height: 135px; width: 100%; }
    @media (max-width: 659px) {
      .charts-grid-2x2 { grid-template-columns: 1fr; gap: 7px; }
      .c-main { height: 185px; }
      .c-rad { height: 130px; }
      .c-sub { height: 120px; }
      .c-lights { height: 100px; }
    }
    .pd-head-row { display: flex; align-items: center; gap: 10px; margin-bottom: 8px; flex-wrap: wrap; }
    .pd-score-box { display: flex; flex-direction: column; align-items: center; justify-content: center; min-width: 60px; padding: 5px 9px; border-radius: 11px; background: linear-gradient(145deg, #1e293b, #0f172a); border: 2px solid #facc15; flex-shrink: 0; }
    .pd-score-box.hi { border-color: #22c55e; background: linear-gradient(145deg, rgba(22,163,74,0.28), #0f172a); }
    .pd-score-box.mid { border-color: #f59e0b; background: linear-gradient(145deg, rgba(217,119,6,0.25), #0f172a); }
    .pd-score-box.low { border-color: #ef4444; background: linear-gradient(145deg, rgba(220,38,38,0.25), #0f172a); }
    .pd-score-num { font-size: 21px; font-weight: 900; line-height: 1.05; color: #facc15; }
    .pd-score-box.hi .pd-score-num { color: #4ade80; }
    .pd-score-box.low .pd-score-num { color: #f87171; }
    .pd-score-lbl { font-size: 9.8px; font-weight: 700; color: #cbd5e1; margin-top: 2px; }
    .pd-head-right { flex: 1; min-width: 180px; }
    .sev-tag { display: inline-block; font-size: 10px; font-weight: 800; padding: 0.5px 5px; border-radius: 4px; margin-right: 4px; vertical-align: middle; }
    .sev-tag.crit { background: #991b1b; color: #fef08a; border: 1px solid #ef4444; }
    .sev-tag.high { background: rgba(239,68,68,0.25); color: #fca5a5; border: 1px solid #f87171; }
    .sev-tag.med { background: rgba(245,158,11,0.24); color: #fde68a; border: 1px solid #f59e0b; }
    .sev-tag.low { background: rgba(56,189,248,0.2); color: #bae6fd; border: 1px solid #38bdf8; }
    .pd-price-strip { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; margin-top: 7px; padding: 7px 9px; border-radius: 9px; background: rgba(9,14,26,0.85); border: 1px dashed #334155; font-size: 11.8px; color: #e2e8f0; }
    .chart-sec-hd { display: flex; justify-content: space-between; align-items: center; margin: 2px 0 6px 0; font-size: 12px; font-weight: 800; color: #94a3b8; }
    .pane-box { cursor: pointer; position: relative; transition: border-color .15s; }
    .pane-box:hover { border-color: #38bdf8; }
    /* 小图禁用画布自身鼠标/触控事件，彻底杜绝小图弹出白框遮挡，轻点即高清放大 */
    .pane-box .c-main, .pane-box .c-rad, .pane-box .c-sub, .pane-box .c-lights, .pane-box .c-intraday { pointer-events: none; }
    .pane-hd-row { display: flex; justify-content: space-between; align-items: center; gap: 6px; margin-bottom: 3px; }
    .pane-hd-row .pane-txt { margin-bottom: 0; flex: 1; min-width: 0; }
    .pane-zoom-tag { font-size: 9.8px; font-weight: 700; color: #93c5fd; background: rgba(30,58,138,0.45); border: 1px solid rgba(56,189,248,0.35); border-radius: 4px; padding: 1px 5px; white-space: nowrap; flex-shrink: 0; }
    /* 实时分时图卡片（水上红 / 水下绿 / 昨收基准线 / 达区间才标） */
    .intraday-box { background: #0e131d; border: 1px solid #26344d; border-radius: 11px; padding: 7px 9px; margin-bottom: 10px; cursor: pointer; transition: border-color .15s; }
    .intraday-box:hover { border-color: #38bdf8; }
    .intraday-box .c-intraday { height: 158px; width: 100%; pointer-events: none; }
    .fs-status-pills { display: flex; flex-wrap: wrap; gap: 5px; align-items: center; margin-top: 3px; font-size: 10.8px; color: #94a3b8; }
    .fs-tag { display: inline-block; padding: 1px 6px; border-radius: 4px; font-size: 10.2px; font-weight: 800; }
    .fs-tag.up { background: rgba(239,68,68,0.2); color: #fca5a5; border: 1px solid rgba(248,113,113,0.45); }
    .fs-tag.dn { background: rgba(34,197,94,0.2); color: #86efac; border: 1px solid rgba(74,222,128,0.45); }
    .fs-tag.hit { background: rgba(250,204,21,0.22); color: #fef08a; border: 1px solid rgba(250,204,21,0.5); }
    .wash-box { margin-bottom: 7px; padding: 8px 10px; border-radius: 9px; border: 1.5px solid #334155; background: rgba(15,23,42,0.92); font-size: 11.6px; line-height: 1.55; color: #e2e8f0; }
    .wash-box.shield { border-color: #22c55e; background: linear-gradient(135deg, rgba(20,83,45,0.34), rgba(15,23,42,0.94)); }
    .wash-box.dump { border-color: #ef4444; background: linear-gradient(135deg, rgba(127,29,29,0.42), rgba(15,23,42,0.94)); }
    .wash-box.strong { border-color: #facc15; background: linear-gradient(135deg, rgba(113,63,18,0.32), rgba(15,23,42,0.94)); }
    .wash-hd { display: flex; justify-content: space-between; align-items: center; gap: 6px; flex-wrap: wrap; margin-bottom: 4px; }
    .wash-title { font-weight: 900; font-size: 12.2px; color: #fff; }
    .wash-badge { padding: 1.5px 8px; border-radius: 999px; font-size: 10.6px; font-weight: 800; }
    .wash-badge.shield { background: #16a34a; color: #fff; }
    .wash-badge.dump { background: #dc2626; color: #fff; }
    .wash-badge.strong { background: #d97706; color: #fff; }
    .wash-badge.wait { background: #1e293b; color: #93c5fd; border: 1px solid #38bdf8; }
    .wash-metrics { display: flex; flex-wrap: wrap; gap: 5px; margin: 4px 0; font-size: 10.6px; }
    .wm-pill { padding: 1.5px 6px; border-radius: 5px; background: rgba(30,41,59,0.92); border: 1px solid #334155; color: #cbd5e1; }
    .wm-pill b.g { color: #4ade80; } .wm-pill b.r { color: #f87171; } .wm-pill b.y { color: #facc15; }
    .wash-adv { color: #f1f5f9; font-size: 11.6px; }
    .dip-confirm-bar { margin-top: 5px; padding: 5px 8px; border-radius: 7px; font-size: 11.2px; font-weight: 800; line-height: 1.45; }
    .dip-confirm-bar.ok { background: rgba(22,163,74,0.24); border: 1px solid #4ade80; color: #bbf7d0; }
    .dip-confirm-bar.bad { background: rgba(220,38,38,0.28); border: 1px solid #f87171; color: #fecaca; }
    .dip-confirm-bar.wait { background: rgba(30,58,138,0.28); border: 1px solid #60a5fa; color: #bfdbfe; }
    .cond-script-box { margin-top: 8px; padding: 8px 10px; border-radius: 9px; background: rgba(9,14,26,0.94); border: 1px dashed #38bdf8; font-size: 11.5px; line-height: 1.62; color: #e2e8f0; }
    .cond-script-hd { font-weight: 900; color: #38bdf8; margin-bottom: 3px; display: flex; justify-content: space-between; align-items: center; gap: 6px; flex-wrap: wrap; }
    .lw-delta-tag { font-size: 10.2px; font-weight: 800; padding: 1px 5px; border-radius: 4px; margin-left: 4px; }
    .lw-delta-tag.up { background: rgba(220,38,38,0.22); color: #fca5a5; border: 1px solid rgba(248,113,113,0.45); }
    .lw-delta-tag.dn { background: rgba(22,163,74,0.22); color: #86efac; border: 1px solid rgba(74,222,128,0.45); }
    /* 板块 / 概念 / 公司简述预览条 + 全部详情按钮 */
    .pd-prof-box { margin-bottom: 8px; padding: 8px 10px; border-radius: 10px; background: rgba(15,23,42,0.82); border: 1px solid #27344d; font-size: 11.6px; line-height: 1.5; color: #cbd5e1; }
    .pd-prof-top { display: flex; align-items: center; justify-content: space-between; gap: 6px; flex-wrap: wrap; margin-bottom: 4px; }
    .pd-prof-tags { display: flex; flex-wrap: wrap; align-items: center; gap: 4px; flex: 1; min-width: 0; }
    .prof-ind-chip { display: inline-block; padding: 1.5px 7px; border-radius: 5px; font-size: 10.8px; font-weight: 800; background: rgba(37,99,235,0.26); color: #93c5fd; border: 1px solid rgba(59,130,246,0.5); white-space: nowrap; }
    .prof-con-chip { display: inline-block; padding: 1px 6px; border-radius: 5px; font-size: 10.4px; font-weight: 700; background: rgba(180,83,9,0.22); color: #fde68a; border: 1px solid rgba(245,158,11,0.4); white-space: nowrap; }
    .prof-more-btn { border: 1px solid #38bdf8; background: rgba(14,165,233,0.18); color: #bae6fd; border-radius: 7px; padding: 3px 8px; font-size: 11px; font-weight: 800; cursor: pointer; white-space: nowrap; flex-shrink: 0; }
    .prof-more-btn:active { background: #0284c7; color: #fff; }
    .pd-prof-brief { font-size: 11.4px; color: #94a3b8; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; line-height: 1.48; }
    /* V15.8 极简说人话诊断卡 & 傻瓜5按钮 & 长图截图预览层 */
    .cs-act-bar { display: grid; grid-template-columns: repeat(5, 1fr); gap: 6px; margin-bottom: 10px; }
    @media (max-width: 520px) { .cs-act-bar { grid-template-columns: repeat(3, 1fr); } }
    .cs-act-btn { display: inline-flex; align-items: center; justify-content: center; gap: 3px; background: #141d2e; color: #e2e8f0; border: 1px solid #2b3b55; border-radius: 9px; padding: 7px 6px; font-size: 11.8px; font-weight: 800; cursor: pointer; white-space: nowrap; transition: all .15s; }
    .cs-act-btn:active { transform: scale(0.97); }
    .cs-act-btn.primary { background: linear-gradient(135deg, #2563eb, #4f46e5); color: #fff; border-color: #60a5fa; }
    .cs-act-btn.calc { background: linear-gradient(135deg, #f59e0b, #ea580c); color: #fff; border-color: #fde68a; }
    .cs-act-btn.lw { background: rgba(13,148,136,0.22); color: #5eead4; border-color: #14b8a6; }
    .cs-act-btn.lw.warn { background: rgba(180,83,9,0.28); color: #fde68a; border-color: #f59e0b; }
    .cs-act-btn.lw.danger { background: rgba(185,28,28,0.34); color: #fecaca; border-color: #ef4444; }
    .cs-act-btn.shot { background: linear-gradient(135deg, #059669, #0d9488); color: #fff; border-color: #34d399; }
    .cs-act-btn.done { background: rgba(22,163,74,0.22); color: #86efac; border-color: #22c55e; }
    .ht-card { background: linear-gradient(145deg, #10192b, #0b111e); border: 1.8px solid #38bdf8; border-radius: 13px; padding: 12px 13px; margin-bottom: 10px; }
    .ht-card.buy { border-color: #22c55e; background: linear-gradient(145deg, rgba(20,83,45,0.32), #0b111e); }
    .ht-card.warn { border-color: #f59e0b; background: linear-gradient(145deg, rgba(120,53,15,0.30), #0b111e); }
    .ht-card.stop { border-color: #ef4444; background: linear-gradient(145deg, rgba(127,29,29,0.36), #0b111e); }
    .ht-top { display: flex; align-items: center; gap: 10px; margin-bottom: 9px; }
    .ht-score { min-width: 54px; padding: 5px 8px; border-radius: 10px; text-align: center; background: #0f172a; border: 2px solid #facc15; flex-shrink: 0; }
    .ht-score.hi { border-color: #22c55e; }
    .ht-score.low { border-color: #ef4444; }
    .ht-score .n { font-size: 20px; font-weight: 900; line-height: 1.05; color: #facc15; }
    .ht-score.hi .n { color: #4ade80; }
    .ht-score.low .n { color: #f87171; }
    .ht-score .l { font-size: 9.8px; color: #94a3b8; font-weight: 700; margin-top: 2px; }
    .ht-head-main { flex: 1; min-width: 0; }
    .ht-verdict { font-size: 15.5px; font-weight: 900; color: #fff; line-height: 1.3; }
    .ht-meta-row { display: flex; flex-wrap: wrap; align-items: center; gap: 5px; margin-top: 4px; font-size: 11px; color: #94a3b8; }
    .ht-lines { display: flex; flex-direction: column; gap: 6px; }
    .ht-line { background: rgba(15,23,42,0.78); border: 1px solid rgba(148,163,184,0.16); border-radius: 9px; padding: 7px 10px; font-size: 12.6px; line-height: 1.58; color: #f1f5f9; }
    .ht-line.act { background: rgba(15,23,42,0.95); border-color: #334155; }
    .ht-line.act.buy { border-color: rgba(74,222,128,0.5); }
    .ht-line.act.stop { border-color: rgba(248,113,113,0.5); }
    .ht-lbl { display: inline-block; font-size: 11px; font-weight: 900; padding: 1px 6px; border-radius: 5px; margin-right: 6px; vertical-align: 1px; background: #1e293b; color: #38bdf8; }
    .ht-lbl.money { color: #facc15; }
    .ht-lbl.price { color: #4ade80; }
    .ht-lbl.todo { color: #fb923c; }
    .ht-lbl.bad { background: #7f1d1d; color: #fef08a; }
    .ht-price-row { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 7px; }
    .ht-px-chip { flex: 1; min-width: 110px; background: #111827; border: 1px solid #26344d; border-radius: 8px; padding: 5px 8px; text-align: center; }
    .ht-px-chip .k { font-size: 10.2px; color: #94a3b8; font-weight: 700; }
    .ht-px-chip .v { font-size: 13px; font-weight: 900; margin-top: 1px; }
    .ht-tags-row { display: flex; flex-wrap: wrap; gap: 5px; margin-top: 7px; }
    .ht-tag { font-size: 10.6px; font-weight: 700; padding: 2px 7px; border-radius: 5px; }
    .ht-tag.good { background: rgba(22,163,74,0.2); color: #86efac; border: 1px solid rgba(74,222,128,0.38); }
    .ht-tag.bad { background: rgba(220,38,38,0.22); color: #fca5a5; border: 1px solid rgba(248,113,113,0.42); }
    .ht-tag.warn { background: rgba(217,119,6,0.22); color: #fde68a; border: 1px solid rgba(251,191,36,0.42); }
    .fs-mini-alert { margin-bottom: 6px; padding: 6px 9px; border-radius: 8px; font-size: 11.8px; font-weight: 800; line-height: 1.45; }
    .fs-mini-alert.shield { background: rgba(20,83,45,0.34); border: 1px solid #22c55e; color: #bbf7d0; }
    .fs-mini-alert.dump { background: rgba(127,29,29,0.42); border: 1px solid #ef4444; color: #fecaca; }
    .fs-mini-alert.strong { background: rgba(113,63,18,0.34); border: 1px solid #facc15; color: #fef08a; }
    .shot-wm { display: none; text-align: center; font-size: 10.5px; color: #64748b; padding-top: 8px; margin-top: 6px; border-top: 1px dashed #1e293b; }
    .capturing-shot .shot-wm { display: block; }
    .shot-modal-bg { display: none; position: fixed; inset: 0; background: rgba(2,6,14,0.94); backdrop-filter: blur(6px); z-index: 240; align-items: center; justify-content: center; padding: 12px; }
    .shot-modal-bg.show { display: flex; }
    .shot-sheet { width: 100%; max-width: 540px; max-height: 90vh; display: flex; flex-direction: column; background: #0d1424; border: 1.5px solid #34d399; border-radius: 14px; padding: 12px; box-shadow: 0 24px 60px rgba(0,0,0,0.8); }
    .shot-hd { display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 8px; flex-wrap: wrap; }
    .shot-tip { font-size: 12px; color: #86efac; font-weight: 800; line-height: 1.45; }
    .shot-img-wrap { flex: 1; overflow-y: auto; -webkit-overflow-scrolling: touch; border: 1px solid #1e293b; border-radius: 10px; background: #090d16; padding: 4px; text-align: center; }
    .shot-img-wrap img { width: 100%; height: auto; border-radius: 8px; display: block; -webkit-touch-callout: default; user-select: auto; }
    .shot-actions { display: flex; justify-content: flex-end; gap: 8px; margin-top: 10px; flex-wrap: wrap; }
    .btn-shot-home { background: linear-gradient(135deg, #059669, #0d9488); color: #fff; }
    .cz-hd-right { display: flex; align-items: center; gap: 6px; flex-shrink: 0; }
    .cz-shot-btn { border: 1px solid #34d399; background: linear-gradient(135deg, #059669, #0d9488); color: #fff; border-radius: 999px; padding: 4px 10px; font-size: 11.5px; font-weight: 800; cursor: pointer; white-space: nowrap; }
    .prof-hd-btns { display: flex; align-items: center; gap: 6px; flex-shrink: 0; }
    .prof-shot-btn { background: linear-gradient(135deg, #059669, #0d9488); color: #fff; border: 1px solid #34d399; border-radius: 8px; padding: 5px 10px; font-size: 12px; font-weight: 800; cursor: pointer; white-space: nowrap; }

    /* 公司简介/板块概念全量弹窗 */
    .prof-modal-bg { display: none; position: fixed; inset: 0; background: rgba(2,6,14,0.88); backdrop-filter: blur(5px); z-index: 200; align-items: center; justify-content: center; padding: 12px; }
    .prof-modal-bg.show { display: flex; }
    .prof-sheet { width: 100%; max-width: 620px; max-height: 86vh; overflow-y: auto; background: #0d1424; color: #e2e8f0; border: 1.5px solid #38bdf8; border-radius: 14px; padding: 14px 15px; box-shadow: 0 22px 54px rgba(0,0,0,0.72); }
    .prof-sh-hd { display: flex; justify-content: space-between; align-items: center; gap: 8px; padding-bottom: 9px; margin-bottom: 10px; border-bottom: 1px solid #1e293b; }
    .prof-sh-title { font-size: 15.5px; font-weight: 900; color: #facc15; }
    .prof-sh-close { background: #1e293b; color: #f8fafc; border: 1px solid #475569; border-radius: 8px; padding: 5px 11px; font-size: 12px; font-weight: 800; cursor: pointer; }
    .prof-sec { margin-bottom: 11px; }
    .prof-sec-t { font-size: 12px; font-weight: 800; color: #38bdf8; margin-bottom: 5px; }
    .prof-sec-body { font-size: 12.6px; line-height: 1.7; color: #e2e8f0; background: #131c31; border: 1px solid #1f2d47; border-radius: 9px; padding: 9px 11px; }
    .prof-hl-item { padding: 6px 0; border-bottom: 1px dashed #24334f; font-size: 12.2px; line-height: 1.6; }
    .prof-hl-item:last-child { border-bottom: none; padding-bottom: 0; }
    .chart-zoom-bg.show .cs-float-close { display: flex; z-index: 195; }
    /* 左右悬浮居中关闭按钮（滑动页面始终居左中、右中跟随） */
    .cs-float-close { display: none; position: fixed; top: 50%; transform: translateY(-50%); z-index: 155; width: 30px; padding: 11px 4px; background: rgba(15,23,42,0.82); color: #f8fafc; border: 1px solid rgba(148,163,184,0.48); backdrop-filter: blur(6px); -webkit-backdrop-filter: blur(6px); font-size: 13px; font-weight: 900; line-height: 1.1; cursor: pointer; flex-direction: column; align-items: center; justify-content: center; gap: 3px; box-shadow: 0 4px 16px rgba(0,0,0,0.52); user-select: none; -webkit-tap-highlight-color: transparent; }
    .cs-float-close span { font-size: 10px; font-weight: 700; writing-mode: vertical-rl; letter-spacing: 1px; color: #e2e8f0; }
    .cs-float-close.left { left: 0; border-left: none; border-radius: 0 11px 11px 0; }
    .cs-float-close.right { right: 0; border-right: none; border-radius: 11px 0 0 11px; }
    .cs-float-close:active { background: rgba(220,38,38,0.9); color: #fff; }
    .chart-modal-bg.show .cs-float-close { display: flex; }
    /* 单图全屏高清放大层（轻点再关） */
    .chart-zoom-bg { display: none; position: fixed; inset: 0; background: rgba(2,6,14,0.95); backdrop-filter: blur(6px); z-index: 185; align-items: center; justify-content: center; padding: 10px; }
    .chart-zoom-bg.show { display: flex; }
    .chart-zoom-sheet { width: 100%; max-width: 1060px; background: #0b101b; border: 1.5px solid #38bdf8; border-radius: 14px; padding: 10px 12px; box-shadow: 0 24px 60px rgba(0,0,0,0.75); }
    .cz-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; padding-bottom: 7px; margin-bottom: 6px; border-bottom: 1px solid #1e293b; cursor: pointer; }
    .cz-title { font-size: 14px; font-weight: 800; color: #facc15; }
    .cz-tip { font-size: 11.5px; font-weight: 700; color: #e2e8f0; background: #1e293b; border: 1px solid #475569; padding: 4px 10px; border-radius: 999px; white-space: nowrap; }
    .cz-sub { font-size: 11.5px; color: #cbd5e1; margin-bottom: 6px; line-height: 1.45; }
    .cz-canvas-wrap { width: 100%; cursor: pointer; }
    .c-zoom { width: 100%; height: min(64vh, 480px); min-height: 280px; }
    .cz-bot { font-size: 11.5px; color: #64d2ff; margin-top: 6px; padding-top: 6px; border-top: 1px dashed #253046; line-height: 1.45; cursor: pointer; }
    /* 诊断卡内老王明暗盘资金直显条 */
    .pd-lw-strip { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 6px; margin-bottom: 8px; padding: 7px 10px; border-radius: 9px; background: rgba(15,23,42,0.88); border: 1px solid #334155; font-size: 12px; line-height: 1.45; color: #e2e8f0; }
    .pd-lw-strip.good { border-color: rgba(74,222,128,0.45); background: rgba(20,83,45,0.22); }
    .pd-lw-strip.bad { border-color: rgba(248,113,113,0.55); background: rgba(127,29,29,0.28); }
    .pd-lw-strip.miss { border-color: rgba(251,191,36,0.45); background: rgba(120,53,15,0.2); }
    .pd-lw-badge { font-size: 11px; font-weight: 800; padding: 1.5px 7px; border-radius: 999px; background: rgba(30,41,59,0.9); border: 1px solid #475569; color: #facc15; white-space: nowrap; }
    .pd-lw-badge.good { color: #4ade80; border-color: #22c55e; }
    .pd-lw-badge.bad { color: #fca5a5; border-color: #ef4444; }
    .pd-lw-act { font-size: 11px; font-weight: 700; color: #38bdf8; cursor: pointer; text-decoration: underline; white-space: nowrap; }
    /* V15.6 一键诊断股票弹窗 & 综合诊断报告 */
    .btn-diag-hero { background: linear-gradient(135deg, #2563eb, #7c3aed); color: #fff; box-shadow: 0 2px 8px rgba(124,58,237,0.28); }
    .cush-chip { display: inline-flex; align-items: center; padding: 1px 5px; border-radius: 4px; font-size: 10px; font-weight: 800; line-height: 1.2; white-space: nowrap; }
    .cush-chip.thick { background: #dcfce7; color: #166534; border: 1px solid #4ade80; }
    .cush-chip.mid { background: #e0f2fe; color: #0369a1; border: 1px solid #7dd3fc; }
    .cush-chip.thin { background: #fef3c7; color: #92400e; border: 1px solid #fcd34d; }
    .cush-chip.weak { background: #fee2e2; color: #b91c1c; border: 1px solid #fca5a5; }
    .home-fold-bar { margin-bottom: 8px; }
    .home-fold-bar details { background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 9px; padding: 5px 10px; }
    .home-fold-bar summary { list-style: none; cursor: pointer; font-size: 11.8px; font-weight: 700; color: #334155; display: flex; justify-content: space-between; align-items: center; user-select: none; }
    .home-fold-bar summary::-webkit-details-marker { display: none; }
    .home-fold-inner { margin-top: 8px; }
    .toolbar-sec-row { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 6px; padding-top: 6px; border-top: 1px dashed #e2e8f0; align-items: center; }
    .toolbar-sec-lbl { font-size: 11px; color: #64748b; font-weight: 700; }
    .btn-sec { padding: 5px 9px; font-size: 11.5px; border-radius: 7px; }
    .diag-tabs { display: grid; grid-template-columns: 1fr 1fr; gap: 6px; margin-bottom: 10px; background: #f1f5f9; padding: 4px; border-radius: 9px; }
    .diag-tab { border: none; background: transparent; color: #475569; padding: 8px 6px; border-radius: 7px; font-size: 13px; font-weight: 700; cursor: pointer; }
    .diag-tab.active { background: #2563eb; color: #fff; box-shadow: 0 2px 6px rgba(37,99,235,0.28); }
    .diag-drop { border: 2px dashed #93c5fd; background: #eff6ff; border-radius: 12px; padding: 20px 12px; text-align: center; cursor: pointer; color: #1d4ed8; margin-bottom: 10px; transition: all .15s; }
    .diag-drop:active { transform: scale(0.99); background: #dbeafe; }
    .diag-drop .dd-ico { font-size: 28px; margin-bottom: 6px; }
    .diag-drop .dd-t { font-size: 14px; font-weight: 800; }
    .diag-drop .dd-s { font-size: 11.5px; color: #475569; margin-top: 4px; line-height: 1.5; }
    .diag-batch-bar { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; padding: 8px 10px; margin-bottom: 10px; background: #141d2e; border: 1px solid #334155; border-radius: 10px; font-size: 11.8px; color: #94a3b8; }
    .diag-batch-pill { border: 1px solid #475569; background: #0f172a; color: #e2e8f0; border-radius: 999px; padding: 4px 10px; font-size: 11.8px; font-weight: 700; cursor: pointer; }
    .diag-batch-pill.active { background: #facc15; color: #0f172a; border-color: #facc15; }
    .plain-diag { background: linear-gradient(145deg, #10192b, #0b111e); border: 2px solid #38bdf8; border-radius: 14px; padding: 13px 14px; margin-bottom: 11px; }
    .plain-diag.buy { border-color: #22c55e; background: linear-gradient(145deg, rgba(20,83,45,0.34), #0b111e); }
    .plain-diag.warn { border-color: #f59e0b; background: linear-gradient(145deg, rgba(120,53,15,0.34), #0b111e); }
    .plain-diag.stop { border-color: #ef4444; background: linear-gradient(145deg, rgba(127,29,29,0.38), #0b111e); }
    .pd-top { display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 8px; }
    .pd-title { font-size: 15.5px; font-weight: 900; color: #fff; }
    .pd-prob { font-size: 12px; font-weight: 800; padding: 3px 9px; border-radius: 999px; background: rgba(15,23,42,0.85); border: 1px solid rgba(255,255,255,0.2); color: #facc15; }
    .pd-prob.up { color: #4ade80; border-color: rgba(74,222,128,0.5); }
    .pd-prob.dn { color: #f87171; border-color: rgba(248,113,113,0.5); }
    .pd-talk { font-size: 13px; line-height: 1.65; color: #f1f5f9; background: rgba(15,23,42,0.72); border-radius: 10px; padding: 9px 11px; margin-bottom: 9px; border: 1px solid rgba(148,163,184,0.16); }
    .pd-list { display: grid; grid-template-columns: repeat(2, 1fr); gap: 7px; }
    @media (max-width: 600px) { .pd-list { grid-template-columns: 1fr; } }
    .pd-item { background: rgba(20,29,46,0.88); border: 1px solid #1f2b42; border-radius: 8px; padding: 7px 9px; font-size: 12px; line-height: 1.55; color: #e2e8f0; }
    .pd-item b.k { color: #94a3b8; display: block; font-size: 11px; margin-bottom: 2px; }
    .pd-item.full { grid-column: 1 / -1; border-color: #334155; background: rgba(15,23,42,0.92); }
    .pd-verdict-strip { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; justify-content: space-between; padding: 7px 10px; border-radius: 9px; background: rgba(9,14,26,0.9); border: 1px solid rgba(148,163,184,0.24); margin-bottom: 8px; font-size: 12px; }
    .pd-verdict-pill { padding: 2.5px 9px; border-radius: 999px; font-size: 11.5px; font-weight: 900; }
    .pd-verdict-pill.go { background: #16a34a; color: #fff; }
    .pd-verdict-pill.wait { background: #2563eb; color: #fff; }
    .pd-verdict-pill.warn { background: #d97706; color: #fff; }
    .pd-verdict-pill.stop { background: #dc2626; color: #fff; }
    .pd-fold-hm { margin-top: 7px; border-radius: 9px; border: 1px solid #26344d; background: rgba(15,23,42,0.75); overflow: hidden; }
    .pd-fold-hm summary { list-style: none; padding: 7px 10px; font-size: 11.8px; font-weight: 800; color: #cbd5e1; cursor: pointer; display: flex; justify-content: space-between; align-items: center; }
    .pd-fold-hm summary::-webkit-details-marker { display: none; }
    .pd-fold-hm-body { padding: 8px 10px; border-top: 1px dashed #26344d; }
    .pd-hm-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 7px; }
    @media (max-width: 600px) { .pd-hm-grid { grid-template-columns: 1fr; } }
    .pd-hm-box { border-radius: 9px; padding: 8px 10px; font-size: 12px; line-height: 1.55; }
    .pd-hm-box.ok { background: rgba(22,163,74,0.14); border: 1px solid rgba(74,222,128,0.4); color: #dcfce7; }
    .pd-hm-box.miss { background: rgba(239,68,68,0.13); border: 1px solid rgba(248,113,113,0.4); color: #fee2e2; }
    .pd-hm-box .hm-hd { font-size: 11.5px; font-weight: 800; margin-bottom: 4px; }
    /* V16.0 极简4按钮 + 大盘天气条 + 5站点状态机样式 */
    .weather-bar { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 6px; padding: 8px 11px; border-radius: 10px; background: #f8fafc; border: 1.5px solid #cbd5e1; margin-bottom: 8px; font-size: 12px; font-weight: 700; color: #1e293b; cursor: pointer; }
    .weather-bar.warm { background: #f0fdf4; border-color: #4ade80; color: #166534; }
    .weather-bar.freeze { background: #fffbeb; border-color: #fbbf24; color: #92400e; }
    .weather-bar.diverge { background: #fef2f2; border-color: #f87171; color: #991b1b; }
    .wb-right { font-size: 11px; font-weight: 700; color: #475569; display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
    .core-4bar { display: grid; grid-template-columns: repeat(4, 1fr); gap: 7px; margin-bottom: 7px; }
    @media (max-width: 520px) { .core-4bar { grid-template-columns: repeat(2, 1fr); gap: 6px; } }
    .core-4btn { border: none; border-radius: 10px; padding: 10px 8px; font-size: 13px; font-weight: 800; cursor: pointer; display: inline-flex; align-items: center; justify-content: center; gap: 5px; box-shadow: 0 2px 6px rgba(15,23,42,0.1); transition: transform .12s; }
    .core-4btn:active { transform: scale(0.97); }
    .core-4btn.c-screen { background: linear-gradient(135deg, #7c3aed, #6d28d9); color: #fff; }
    .core-4btn.c-lw { background: linear-gradient(135deg, #0d9488, #0f766e); color: #fff; }
    .core-4btn.c-diag { background: linear-gradient(135deg, #2563eb, #4f46e5); color: #fff; }
    .core-4btn.c-ref { background: linear-gradient(135deg, #059669, #10b981); color: #fff; }
    .sec-strip { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; margin-bottom: 8px; }
    .sec-pill-btn { border: 1px solid #cbd5e1; background: #f8fafc; color: #334155; border-radius: 8px; padding: 5px 9px; font-size: 11.5px; font-weight: 700; cursor: pointer; text-decoration: none; display: inline-flex; align-items: center; gap: 3px; }
    .sec-pill-btn.shot { background: #ecfdf5; border-color: #6ee7b7; color: #065f46; }
    .sec-pill-btn.del { background: #fef2f2; border-color: #fca5a5; color: #b91c1c; }
    .vtab-t1 { border-color: #16a34a; background: #f0fdf4; color: #166534; }
    .vtab-t1.active { background: #15803d; color: #fff; border-color: #15803d; box-shadow: 0 2px 8px rgba(21,128,61,0.28); }
    .vtab-t0 { border-color: #d97706; background: #fffbeb; color: #92400e; }
    .vtab-t0.active { background: #d97706; color: #fff; border-color: #d97706; }
    .vtab-drawer { border-color: #94a3b8; background: #f1f5f9; color: #475569; }
    .vtab-drawer.active { background: #334155; color: #f8fafc; border-color: #334155; }
    .drawer-ctrl { display: none; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 6px; padding: 7px 10px; margin-bottom: 8px; background: #f8fafc; border: 1px dashed #94a3b8; border-radius: 9px; font-size: 11.8px; color: #475569; }
    .drawer-ctrl.show { display: flex; }
    .stk-sc.pnl-up { background: #dc2626; color: #fff; font-size: 10.5px; padding: 1px 5px; }
    .stk-sc.pnl-dn { background: #16a34a; color: #fff; font-size: 10.5px; padding: 1px 5px; }
    .stk-sc.t1-lock { background: linear-gradient(135deg, #047857, #059669); color: #fef08a; font-size: 10.5px; }
    .stk-sc.prep-dist { background: #e0e7ff; color: #3730a3; font-size: 10px; }
    .ht-score.pnl-up { border-color: #ef4444; background: rgba(127,29,29,0.35); }
    .ht-score.pnl-up .n { color: #fca5a5; font-size: 17px; }
    .ht-score.pnl-dn { border-color: #22c55e; background: rgba(20,83,45,0.35); }
    .ht-score.pnl-dn .n { color: #86efac; font-size: 17px; }
    .ht-score.t1-lock { border-color: #10b981; background: rgba(6,78,59,0.4); }
    .ht-score.t1-lock .n { color: #fef08a; }
    /* V16.1 7×24 突发新闻雷达条（平时无大事完全隐藏，命中黑天鹅/超级利好才亮起） */
    .news-radar-bar { display: none; border-radius: 10px; padding: 8px 11px; margin-bottom: 8px; font-size: 12px; line-height: 1.5; border: 1.5px solid #cbd5e1; background: #fff; }
    .news-radar-bar.show { display: block; }
    .news-radar-bar.swan { background: #fef2f2; border-color: #ef4444; color: #991b1b; }
    .news-radar-bar.catalyst { background: #f0fdf4; border-color: #22c55e; color: #166534; }
    .nr-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; cursor: pointer; font-weight: 800; }
    .nr-head-main { flex: 1; min-width: 0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .nr-list { display: none; margin-top: 7px; padding-top: 7px; border-top: 1px dashed rgba(15,23,42,0.16); flex-direction: column; gap: 6px; }
    .nr-list.open { display: flex; }
    .nr-item { background: rgba(255,255,255,0.88); border: 1px solid rgba(15,23,42,0.1); border-radius: 8px; padding: 7px 9px; color: #1e293b; font-size: 11.8px; line-height: 1.55; }
    .nr-item.swan { border-left: 3px solid #dc2626; }
    .nr-item.catalyst { border-left: 3px solid #16a34a; }
    .nr-meta { display: flex; flex-wrap: wrap; align-items: center; gap: 5px; margin-bottom: 3px; font-size: 11px; }
    .nr-tag { padding: 1px 6px; border-radius: 4px; font-weight: 800; font-size: 10.5px; }
    .nr-tag.swan { background: #dc2626; color: #fff; }
    .nr-tag.catalyst { background: #16a34a; color: #fff; }
    .nr-stk-btn { border: 1px solid #93c5fd; background: #eff6ff; color: #1d4ed8; border-radius: 4px; padding: 0.5px 5px; font-size: 10.5px; font-weight: 700; cursor: pointer; }
    .nr-modal-box { margin-top: 8px; padding: 8px 10px; border-radius: 9px; background: #111827; border: 1px solid #334155; font-size: 11.8px; line-height: 1.55; color: #e2e8f0; }
    .nr-modal-item { padding: 5px 0; border-bottom: 1px dashed #24324a; }
    .nr-modal-item:last-child { border-bottom: none; padding-bottom: 0; }
    /* V16.2 高胜率优选模式开关与首选徽章 */
    .sec-pill-btn.hw-on { background: linear-gradient(135deg, #15803d, #059669); color: #fef08a; border-color: #16a34a; box-shadow: 0 2px 6px rgba(21,128,61,0.28); }
    .sec-pill-btn.hw-off { background: #f1f5f9; color: #475569; border-color: #cbd5e1; }
    .tag-chip.hw-top1 { background: linear-gradient(135deg, #15803d, #047857); color: #fef08a; border: 1px solid #16a34a; font-weight: 900; }
    .tag-chip.hw-top2 { background: #dcfce7; color: #166534; border: 1px solid #4ade80; font-weight: 800; }
    /* V17.0 显著买卖总指挥条 + 本金与盈亏透视镜 + 傻瓜执行牌 */
    .v17-cmd-bar { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 6px; padding: 9px 12px; border-radius: 10px; margin-bottom: 8px; font-size: 12.2px; font-weight: 800; line-height: 1.45; border: 2px solid #cbd5e1; background: #f8fafc; color: #0f172a; }
    .v17-cmd-bar.lock { background: #fef2f2; border-color: #ef4444; color: #991b1b; }
    .v17-cmd-bar.go { background: #f0fdf4; border-color: #22c55e; color: #166534; }
    .v17-cmd-bar.sell { background: #fff7ed; border-color: #f97316; color: #9a3412; }
    .v17-cmd-sub { font-size: 11px; font-weight: 600; opacity: 0.92; }
    .sec-pill-btn.cap-pill { background: #fefce8; color: #854d0e; border-color: #eab308; font-weight: 800; }
    .rmb-row { margin-top: 3px; font-size: 10.6px; line-height: 1.38; color: #334155; background: #f8fafc; border: 1px dashed #cbd5e1; border-radius: 6px; padding: 3px 6px; }
    .rmb-row.good { background: #f0fdf4; border-color: #86efac; color: #166534; }
    .rmb-row.bad { background: #fef2f2; border-color: #fca5a5; color: #991b1b; }
    .rmb-row.warn { background: #fffbeb; border-color: #fcd34d; color: #92400e; }
    .v17-exec-card { background: linear-gradient(135deg, rgba(15,23,42,0.96), rgba(30,41,59,0.92)); border: 2px solid #facc15; border-radius: 12px; padding: 10px 12px; margin-bottom: 9px; color: #f8fafc; }
    .v17-exec-card.buy { border-color: #22c55e; background: linear-gradient(135deg, rgba(20,83,45,0.38), rgba(11,17,30,0.96)); }
    .v17-exec-card.stop { border-color: #ef4444; background: linear-gradient(135deg, rgba(127,29,29,0.42), rgba(11,17,30,0.96)); }
    .v17-exec-card.sell { border-color: #f97316; background: linear-gradient(135deg, rgba(124,45,18,0.42), rgba(11,17,30,0.96)); }
    .v17-exec-hd { display: flex; justify-content: space-between; align-items: center; gap: 6px; flex-wrap: wrap; font-size: 13.5px; font-weight: 900; color: #facc15; margin-bottom: 6px; }
    .v17-exec-grid { display: grid; grid-template-columns: repeat(2, 1fr); gap: 6px; margin-bottom: 6px; }
    @media (max-width: 560px) { .v17-exec-grid { grid-template-columns: 1fr; } }
    .v17-ex-cell { background: rgba(9,14,26,0.82); border: 1px solid rgba(148,163,184,0.22); border-radius: 8px; padding: 6px 8px; font-size: 11.8px; line-height: 1.5; }
    .v17-ex-cell b.lbl { display: block; font-size: 10.6px; color: #94a3b8; margin-bottom: 2px; }
    .v17-rmb-strip { display: grid; grid-template-columns: repeat(4, 1fr); gap: 5px; margin-top: 6px; }
    @media (max-width: 560px) { .v17-rmb-strip { grid-template-columns: repeat(2, 1fr); } }
    .v17-rmb-chip { background: rgba(9,14,26,0.9); border: 1px solid #26344d; border-radius: 7px; padding: 5px 6px; text-align: center; }
    .v17-rmb-chip .k { font-size: 10px; color: #94a3b8; }
    .v17-rmb-chip .v { font-size: 12.6px; font-weight: 900; margin-top: 1px; }
    .cap-quick-row { display: flex; flex-wrap: wrap; gap: 6px; margin: -4px 0 10px 0; }
    .cap-mode-card { border: 1.5px solid #cbd5e1; border-radius: 10px; padding: 9px 10px; margin-bottom: 8px; cursor: pointer; background: #f8fafc; transition: all .15s; }
    .cap-mode-card.active { border-color: #16a34a; background: #f0fdf4; box-shadow: 0 2px 8px rgba(22,163,74,0.16); }
    .cap-mode-hd { display: flex; justify-content: space-between; align-items: center; gap: 6px; font-size: 13px; font-weight: 800; color: #0f172a; margin-bottom: 4px; }
    .cap-mode-stats { font-size: 11.6px; color: #334155; line-height: 1.55; }
    .v17-cmd-wrap { display: flex; flex-direction: column; gap: 5px; width: 100%; }
    .v17-cmd-top { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 6px; width: 100%; }
    .v17-live-ops { display: flex; flex-direction: column; gap: 4px; width: 100%; padding-top: 6px; border-top: 1px dashed rgba(15,23,42,0.16); font-weight: 600; font-size: 11.6px; }
    .v17-op-line { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 6px; background: rgba(255,255,255,0.82); border: 1px solid rgba(15,23,42,0.1); border-radius: 7px; padding: 5px 8px; color: #0f172a; cursor: pointer; }
    .v17-op-line:active { transform: scale(0.99); }
    .v17-op-line.sell { background: #fff7ed; border-color: #fb923c; color: #9a3412; }
    .v17-op-line.danger { background: #fef2f2; border-color: #ef4444; color: #991b1b; }
    .v17-op-line.buy { background: #f0fdf4; border-color: #4ade80; color: #166534; }
    .v17-op-line.hold { background: #eff6ff; border-color: #93c5fd; color: #1e40af; }
    .v17-op-line.wait { background: #fefce8; border-color: #facc15; color: #854d0e; }
    .v17-op-tag { display: inline-block; padding: 1px 6px; border-radius: 4px; font-size: 10.5px; font-weight: 800; margin-right: 4px; background: #0f172a; color: #facc15; }
    .v17-op-line.sell .v17-op-tag { background: #ea580c; color: #fff; }
    .v17-op-line.danger .v17-op-tag { background: #dc2626; color: #fff; }
    .v17-op-line.buy .v17-op-tag { background: #16a34a; color: #fff; }
    .v17-op-line.hold .v17-op-tag { background: #2563eb; color: #fff; }
    .v17-op-line.wait .v17-op-tag { background: #ca8a04; color: #fff; }
    .fail-reasons-row { display: flex; flex-wrap: wrap; gap: 3px; margin-top: 3px; justify-content: center; }
    .fail-chip { display: inline-block; padding: 1.5px 6px; border-radius: 4px; font-size: 10.2px; font-weight: 800; background: #fef2f2; color: #b91c1c; border: 1px solid #fca5a5; white-space: nowrap; }
    .fail-chip.wait { background: #fffbeb; color: #b45309; border-color: #fcd34d; }
    .fail-chip.prep { background: #eef2ff; color: #3730a3; border-color: #a5b4fc; }
    .modal-fail-box { margin-top: 7px; padding: 7px 9px; border-radius: 8px; background: rgba(127,29,29,0.28); border: 1px solid rgba(248,113,113,0.45); font-size: 11.6px; line-height: 1.6; color: #fecaca; }
    .modal-fail-box.wait { background: rgba(120,53,15,0.26); border-color: rgba(251,191,36,0.45); color: #fde68a; }
    .modal-fail-box b.fh { display: block; font-size: 11.2px; margin-bottom: 3px; color: #fff; }





  </style>
</head>
<body>
  <div id="globalRefreshBar" class="global-refresh-bar">
    <span id="globalRefreshMsg">⏳ 正在刷新...</span>
    <div class="grb-btns">
      <button class="grb-btn" id="grbReloadBtn" style="display:none;" onclick="location.reload()">🔄 强刷整页</button>
      <button class="grb-btn" onclick="hideGlobalRefresh()">✕</button>
    </div>
  </div>
  <div class="wrap" id="mainHomeWrap">
    <div class="top">
      <div>
        <h1>📋 V17.4 极简执行驾驶舱 · 评价零打架 · 未验/不符明示原因</h1>
        <div class="meta" id="metaLine">更新：-- ｜ 现价刷新：--</div>
      </div>
      <div class="meta" id="livePill" style="cursor:pointer;padding:4px 9px;background:#ecfdf5;color:#059669;border-radius:999px;font-weight:600;" onclick="toggleAutoLive()">🟢 现价15秒自动刷新</div>
    </div>
    <!-- 区1：大盘天气条（安静一目了然，点击展开大盘与东财/老王板块资金中枢） -->
    <div id="weatherBar" class="weather-bar" onclick="toggleMarketDetails()">
      <span id="weatherMainTxt">🧭 大盘天气监测中...</span>
      <span class="wb-right">
        <span id="weatherSubTxt">现价等待刷新</span>
        <span style="color:#2563eb;">详情 ▾</span>
      </span>
    </div>
    <div id="marketDetailsWrap" style="display:none;margin-bottom:8px;">
      <div id="breadthBar" class="breadth-bar" style="margin-bottom:6px;"></div>
      <div id="hubBar" class="hub-bar" style="margin-bottom:0;"></div>
    </div>
    <!-- V16.1 7×24 突发新闻雷达（平时无大事自动隐藏，命中持仓/待买黑天鹅或超级利好才亮起） -->
    <div id="newsRadarBar" class="news-radar-bar"></div>
    <!-- 9:25 集合竞价一锤定音面板 -->
    <div id="auctionBar" class="auction-bar"></div>
    <!-- 区1.5：V17.0 显著买卖总指挥条（禁买红锁 / 今日必卖 / 可买提醒一目了然） -->
    <div id="v17CommandBar" class="v17-cmd-bar">🧭 V17.0 买卖执行总指挥加载中...</div>
    <!-- 区2：V16.0 极简 4 大核心按钮（全系统不重复、不迷惑） -->
    <div class="core-4bar" data-html2canvas-ignore="true">
      <button class="core-4btn c-screen" id="btnScreen" onclick="openScreenModal()">🎯 选股</button>
      <button class="core-4btn c-lw" id="btnSmartLw" onclick="goFetchSmartLaowang()">⚡ 验老王</button>
      <button class="core-4btn c-diag" onclick="openDiagnoseModal('text')">🩺 诊股</button>
      <button class="core-4btn c-ref" id="btnLocalRefresh" onclick="unifiedSmartRefresh()">🔄 刷新</button>
    </div>
    <!-- 区3：轻量次级条 + 折叠工具 -->
    <div class="sec-strip" data-html2canvas-ignore="true">
      <button class="sec-pill-btn cap-pill" id="btnCapitalCfg" onclick="openCapitalModal()">💰 本金: 10万 ▾</button>
      <button class="sec-pill-btn hw-on" id="btnHighWinMode" onclick="cycleV17Mode()">🛡️ V17稳健·卖7T5</button>
      <a class="sec-pill-btn" href="./forward.html">📊 前向追踪</a>
      <a class="sec-pill-btn" href="./backtest.html">🔬 赛马回测</a>
      <button class="sec-pill-btn shot" id="btnHomeShot" onclick="captureHomeScreenshot()">📸 整页截图</button>
      <button class="sec-pill-btn del" id="btnBatchDel" onclick="openBatchDeleteModal()">🗑️ 删选中</button>
      <button class="sec-pill-btn" onclick="toggleHomeTools()">🛠️ 更多工具 ▾</button>
      <input type="file" id="ocrFileInput" accept="image/*" style="display:none" onchange="handleOcrFile(event)">
    </div>
    <div id="homeToolsWrap" style="display:none;margin-bottom:8px;padding:7px 9px;background:#f8fafc;border:1px solid #e2e8f0;border-radius:9px;" data-html2canvas-ignore="true">
      <div style="display:flex;flex-wrap:wrap;gap:6px;align-items:center;">
        <button class="btn btn-gray btn-sec" id="btnRefreshFund" onclick="triggerFullPoolRecalc()">☁️ 云端全池重算</button>
        <button class="btn btn-teal btn-sec" onclick="goFetchLaowang()">⚡ 强制全池验老王</button>
        <button class="btn btn-amber btn-sec" onclick="toggleAuctionPanel()">🔔 9:25竞价板</button>
        <button class="btn btn-gray btn-sec" onclick="openImportModal()">📋 手动粘贴老王</button>
        <button class="btn btn-gray btn-sec" id="btnBind" onclick="openPatModal()">⚙️ 绑定遥控器</button>
      </div>
    </div>
    <div id="statusBar" class="status-bar"></div>
    <div id="holdAlarmBar" class="hold-alarm"></div>
    <!-- 区4：V16.0 五站点单行道标签（持仓 / 今日可买T+1 / 今日新选T0 / 诊股自选 / 预备与过期抽屉） -->
    <div class="view-tabs">
      <button class="vtab vtab-hold" id="tabHold" onclick="handleTabTap('hold')">💼 持仓 (<span id="tCntHold">0</span>)</button>
      <button class="vtab vtab-t1" id="tabT1" onclick="handleTabTap('t1_buy')">🎯 今日可买 T+1 (<span id="tCntT1">0</span>)</button>
      <button class="vtab vtab-t0" id="tabT0" onclick="handleTabTap('t0_new')">📋 今日新选 T0 (<span id="tCntT0">0</span>)</button>
      <button class="vtab vtab-smart" id="tabManualSmart" onclick="handleTabTap('manual_smart')">🩺 诊股/自选 (<span id="tCntSmart">0</span>)</button>
      <button class="vtab vtab-drawer" id="tabDrawer" onclick="handleTabTap('drawer')">📂 预备/过期待清 (<span id="tCntDrawer">0</span>)</button>
    </div>
    <div id="drawerCtrlBar" class="drawer-ctrl" data-html2canvas-ignore="true">
      <div style="display:flex;gap:5px;flex-wrap:wrap;align-items:center;">
        <span>待清筛选：</span>
        <button class="sec-pill-btn" id="drSubAll" onclick="setDrawerSub('all')">全部</button>
        <button class="sec-pill-btn" id="drSubNeedLw" onclick="setDrawerSub('need_lw')">⏳ 待验老王 (<span id="drCntNeedLw">0</span>)</button>
        <button class="sec-pill-btn" id="drSubFail" onclick="setDrawerSub('failed')">❌ 不符合条件 (<span id="drCntFail">0</span>)</button>
        <button class="sec-pill-btn" id="drSubPrep" onclick="setDrawerSub('prep')">🔭 蓄势预备 (<span id="drCntPrep">0</span>)</button>
      </div>
      <button class="btn btn-red btn-sec" id="btnClearExpired" onclick="openClearExpiredModal()">🧹 一键清空不符合条件票</button>
    </div>
    <div class="vtab-hint" id="vtabHintLine">🏆 <b>V17.2 铁律：</b>只做 👑3~4灯启(45%) + 🔥3~5灯底→启(25%) ｜ 09:15前昨选自动转「🎯今日可买T+1」｜ 09:45后回踩-1.5%买 ｜ 对称T+5闭环</div>
    <div class="table-box">
      <table>
        <thead>
          <tr>
            <th>
              <div class="stk-cell">
                <input type="checkbox" class="stk-chk" id="chkAll" onchange="toggleSelectAll(this.checked)">
                <span>分数 · 股票 / 亮点</span>
              </div>
            </th>
            <th class="col-v98">命中信号 / 现价涨幅</th>
            <th class="col-buy">实时裁决 / 当前区间与买卖止损</th>
            <th class="col-lw">老王明暗盘 / 总和</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody id="tbody"></tbody>
      </table>
    </div>
    <div class="foot">
      V17.0 终极定版（切尽5毒瘤：仅3~4灯启+3~5灯底→启 · 满血绿灯 · 周一~周四 · 量比1.1~3.0x · 非亏 ｜ 💎M7纯-1.5%低吸 / 🏆M8分级双枪 ｜ 对称🎯卖7·T+5 / 👑卖10·T+5 ｜ 本金算钱与全池盈亏透视镜）；钉钉由 hold_monitor.py 为持仓发5级强闹钟。
    </div>
  </div>
  <!-- 黑曜石 3 秒交易驾驶舱弹窗（左右悬浮居中关闭按钮） -->
  <div class="chart-modal-bg" id="chartModal" onclick="if(event.target===this) closeChartModal()">
    <button class="cs-float-close left" onclick="event.stopPropagation();closeChartModal()" aria-label="关闭">✕<span>关闭</span></button>
    <button class="cs-float-close right" onclick="event.stopPropagation();closeChartModal()" aria-label="关闭">✕<span>关闭</span></button>
    <div class="chart-sheet" id="chartSheet"></div>
  </div>
  <!-- 单图点击放大高清层（放大后点/滑K线看详情，点左右关闭条或顶部退出） -->
  <div class="chart-zoom-bg" id="chartZoomModal" onclick="if(event.target===this) closeChartZoom()">
    <button class="cs-float-close left" onclick="event.stopPropagation();closeChartZoom()" aria-label="退出放大">✕<span>退出</span></button>
    <button class="cs-float-close right" onclick="event.stopPropagation();closeChartZoom()" aria-label="退出放大">✕<span>退出</span></button>
    <div class="chart-zoom-sheet" id="chartZoomSheet" onclick="event.stopPropagation()">
      <div class="cz-head" onclick="closeChartZoom()">
        <div class="cz-title" id="czTitle">📊 图表放大视图</div>
        <div class="cz-hd-right">
          <button type="button" class="cz-shot-btn" id="btnZoomShot" data-html2canvas-ignore="true" onclick="event.stopPropagation();captureZoomScreenshot()">📸 截图</button>
          <div class="cz-tip" data-html2canvas-ignore="true">点此退出 ✕</div>
        </div>
      </div>
      <div class="cz-sub" id="czSub"></div>
      <div class="cz-canvas-wrap" id="czCanvasWrap">
        <div id="chZoom" class="c-zoom"></div>
      </div>
      <div class="cz-bot" id="czBot" onclick="closeChartZoom()"></div>
    </div>
  </div>
  <!-- 所属板块 / 所属概念 / 公司简介完整弹窗 -->
  <div class="prof-modal-bg" id="profileModal" onclick="if(event.target===this) closeProfileModal()">
    <div class="prof-sheet" id="profileSheet" onclick="event.stopPropagation()"></div>
  </div>
  <!-- 一键长图截图预览与相册保存层 -->
  <div class="shot-modal-bg" id="shotModal" onclick="if(event.target===this) closeShotModal()">
    <div class="shot-sheet" onclick="event.stopPropagation()">
      <div class="shot-hd">
        <div class="shot-tip" id="shotTip">✅ 高清长图已生成！已尝试自动下载，也可<b>长按下方图片 → 保存到相册 / 转发好友</b></div>
      </div>
      <div class="shot-img-wrap"><img id="shotPreviewImg" src="" alt="个股诊断高清长图"></div>
      <div class="shot-actions">
        <a class="btn btn-green" id="shotDownloadLink" href="#" download="stock_diag.png">💾 再次保存PNG</a>
        <button class="btn btn-gray" onclick="closeShotModal()">关闭 ✕</button>
      </div>
    </div>
  </div>
  <!-- 持仓买入 & 卖出平仓记账弹窗 -->
  <div class="modal-bg" id="holdModal">
    <div class="modal">
      <div class="modal-hd-row">
        <h3 id="holdModalTitle">💼 持仓买入 / 卖出记账（独立保险箱永不丢）</h3>
        <button type="button" class="modal-x-btn" onclick="closeModal('holdModal')">✕</button>
      </div>
      <p>持仓同步写入独立 <code>holdings.json</code> 保险箱（升级代码、选股、验资均不会覆盖）；平仓填写卖出价后自动写入 <code>trade_ledger.json</code> 计入实盘真实胜率与盈亏统计。</p>
      <label class="fld-lbl">1. 买入成本价（元）*</label>
      <input id="holdCostInput" type="number" step="0.001" placeholder="例如：9.76" oninput="updateSellPnlPreview()">
      <label class="fld-lbl">2. 高位兜底移动回撤线（%，默认 3.5%，浮盈超8%生效）</label>
      <input id="holdDdInput" type="number" step="0.1" value="3.5" placeholder="默认 3.5%">
      <label class="fld-lbl">3. 买入后最高价（可选，留空自动按成本与现价较大值起步）</label>
      <input id="holdPeakInput" type="number" step="0.001" placeholder="若昨日已买入且创过更高价，可手动填入">
      <label class="fld-lbl">4. 已先卖出一半？填首半卖出价（选填·自动算剩余底仓等效保本价防卖飞）</label>
      <input id="holdHalfSellInput" type="number" step="0.001" placeholder="例如冲+4%先卖半填 10.40，留空表示满仓未卖半" oninput="updateSellPnlPreview()">
      <div class="sell-pnl-prev" id="halfEffPreview" style="display:none;background:#f0fdf4;border-color:#86efac;color:#166534;"></div>
      <div class="modal-actions" style="margin-top:6px;">
        <button type="button" class="btn btn-gray" onclick="closeModal('holdModal')">取消</button>
        <button type="button" class="btn btn-primary" onclick="saveHoldingCost()">💾 保存买入持仓(开钉钉守护)</button>
      </div>
      <div class="sell-close-box" id="sellCloseBox">
        <div class="sell-close-hd">
          <span>💰 卖出平仓并记入实盘统计</span>
          <span style="font-size:11px;color:#b45309;">扣0.20%双边费</span>
        </div>
        <label class="fld-lbl">卖出成交价（元，默认预填最新现价）</label>
        <input id="holdSellPriceInput" type="number" step="0.001" placeholder="输入实际卖出价，如 10.35" oninput="updateSellPnlPreview()">
        <label class="fld-lbl">卖出备注（可选，如：卖10锁利 / 卖7卖半 / 防针止损）</label>
        <input id="holdSellNoteInput" type="text" placeholder="例如：👑卖10锁利 / 🎯卖7卖半 / -4.5%防针损">
        <div class="sell-pnl-prev" id="sellPnlPreview">填入买入价与卖出价后自动试算实盘盈亏</div>
        <div class="modal-actions" style="margin-top:6px;justify-content:space-between;">
          <button type="button" class="btn btn-gray" style="font-size:11.5px;color:#b91c1c;" onclick="clearHoldingCost()">仅清除误录(不计统计)</button>
          <button type="button" class="btn btn-amber" id="btnDoSellClose" onclick="recordSellAndClose()">✅ 确认卖出并记入统计</button>
        </div>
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
      <h3>📋 手动粘贴老王数据（自动写入当前时间戳并清理淘汰票）</h3>
      <p>如未自动跳回，可粘贴多行内容（每行：<code>代码,明盘,暗盘</code>）：</p>
      <textarea id="importText" rows="6" placeholder="粘贴多行 代码,明盘,暗盘 ..."></textarea>
      <div class="modal-actions">
        <button class="btn btn-gray" onclick="closeModal('importModal')">取消</button>
        <button class="btn btn-teal" onclick="applyBatchImport()">一键填入并终筛</button>
      </div>
    </div>
  </div>
  <!-- V14.1 双梯队 + 蓄势预备池选股弹窗 -->
  <div class="modal-bg" id="screenModal">
    <div class="modal">
      <h3>🎯 运行 V15.7 四大王牌 + 箱体倍阳 + 蓄势预备池全主板选股（15~500 亿）</h3>
      <p>主战双梯队严格按V14冠军规则筛选；<b>蓄势预备池物理隔离单列，只标箱顶点火价与箱底淘汰线，绝不混入精选</b>：</p>
      <div class="eng-group-hd">一、第一梯队 · V14 完整2年双半场稳赢主力（自带T+1待低吸守护）</div>
      <label class="chk-row"><input type="checkbox" id="chkEngBox" checked> <b>📦 箱体压紧·倍量出坑</b>（稳健辅攻 · 2年双半场稳赢 · 胜58.7%/均+0.78%）</label>
      <div class="eng-group-hd">二、第二梯队 · 老王真金活水池（须配老王明暗双入/暗吸）</div>
      <label class="chk-row"><input type="checkbox" id="chkEngDragon" checked> <b>🚀 低位龙头强板</b>（低位首/二板+五灯以上 · 严禁追高）</label>
      <label class="chk-row"><input type="checkbox" id="chkEngKw" checked> <b>👑 V15.7 四大王牌关键词共振</b>（低灯启0~4灯 / 底→启接力 / 提纯突 / 提纯吸 · 2年实盘卖10均益+0.89%~+1.92%）</label>
      <label class="chk-row chk-sub"><input type="checkbox" id="chk3Act" checked> ↳ 包含：3图同字共振</label>
      <label class="chk-row chk-sub"><input type="checkbox" id="chk2Act" checked> ↳ 包含：2图同字共振（含2日错峰）</label>
      <div class="eng-group-hd">三、独立雷达观察窗（不推荐买·不做小T·破箱顶晋升一梯队）</div>
      <label class="chk-row"><input type="checkbox" id="chkEngPrep" checked> <b>🔭 蓄势预备池</b>（20日箱体压紧+均线粘合+多灯/VCP苗头 · 破箱底自动淘汰）</label>
      <div class="eng-group-hd">四、旧池清理选项</div>
      <label class="chk-row" style="border-bottom:none;color:#b45309;font-weight:600;">
        <input type="checkbox" id="chkClearOldAuto"> 选股前清空旧自动选股（默认不勾选·绝不自动删票，勾选后才会清空旧自动票）
      </label>
      <div class="modal-actions">
        <button class="btn btn-gray" onclick="closeModal('screenModal')">取消</button>
        <button class="btn btn-purple" onclick="submitRunScreener()">立即双梯队选股</button>
      </div>
    </div>
  </div>
  <!-- V15.6 一键智选弹窗（输入文字 / 导入图片完全统一：先极速加名称进切换对话框，点计算才算） -->
  <div class="modal-bg" id="addModal">
    <div class="modal">
      <div class="modal-hd-row">
        <h3>🩺 一键诊股（手机本地 0.3 秒直出四联图）</h3>
        <button type="button" class="modal-x-btn" onclick="closeModal('addModal')">✕</button>
      </div>
      <p><b>彻底告别等云端 40 秒！</b>输入代码/名称或上传截图后，手机浏览器本地 <b>0.3 秒</b> 直拉历史日K并实时拼接今日行情，当场画出完整四联图、6灯体检与大白话结论。</p>
      <div class="diag-tabs">
        <button type="button" class="diag-tab active" id="diagTabText" onclick="switchDiagnoseTab('text')">⌨️ 输入代码 / 名称</button>
        <button type="button" class="diag-tab" id="diagTabImg" onclick="switchDiagnoseTab('img')">📷 截图 / 图片识股</button>
      </div>
      <div id="diagPaneText">
        <textarea id="addInput" rows="4" enterkeyhint="done" autocomplete="off" autocorrect="off" autocapitalize="off" spellcheck="false" placeholder="点此直接输入股票名称或6位代码（空格/逗号/换行隔开）&#10;例如：数据港 宏达高科 002452"></textarea>
        <div class="modal-actions">
          <button type="button" class="btn btn-gray" onclick="closeModal('addModal')">取消</button>
          <button type="button" class="btn btn-primary" id="btnDoAdd" onclick="submitAddStocks()">⚡ 0.3秒本地诊股并打开</button>
        </div>
      </div>
      <div id="diagPaneImg" style="display:none;">
        <div class="diag-drop" onclick="triggerFilePick(false)">
          <div class="dd-ico">📷</div>
          <div class="dd-t" id="ocrDropTitle">点此选择股票截图 / 拍照识股</div>
          <div class="dd-s">极速 OCR 识别股票名称后直接弹出详情窗，并在<b>手机本地 0.3 秒算出四联图与完整诊断</b>！</div>
          <div class="ocr-preview-box" id="ocrPreviewBox" onclick="event.stopPropagation();triggerFilePick(false)">
            <img id="ocrPreviewImg" class="ocr-preview-img" src="" alt="预览">
            <div class="ocr-preview-meta" id="ocrPreviewMeta">已选截图</div>
          </div>
        </div>
        <div class="modal-actions">
          <button type="button" class="btn btn-gray" onclick="closeModal('addModal')">取消</button>
          <button type="button" class="btn btn-primary" id="btnDoOcrAdd" onclick="submitOcrFastAdd()">⚡ 0.3秒本地诊股并打开</button>
        </div>
      </div>
    </div>
  </div>
  <!-- V17.0 本金与三档模式算钱对话框 -->
  <div class="modal-bg" id="capitalModal">
    <div class="modal" style="max-width:500px;">
      <div class="modal-hd-row">
        <h3>💰 我的本金 &amp; V17.0 交易模式设置</h3>
        <button type="button" class="modal-x-btn" onclick="closeModal('capitalModal')">✕</button>
      </div>
      <p>输入你的实际可用本金，系统自动算出每只票<b>买多少钱、买多少股（100股整数手）</b>，并按2年1596只主板非亏股扣滑点实测数据展示预计盈亏。</p>
      <label class="fld-lbl">可用本金（人民币元）</label>
      <input id="capitalInput" type="number" step="1000" min="5000" placeholder="例如：100000" oninput="renderCapitalModalPreview()">
      <div class="cap-quick-row">
        <button type="button" class="sec-pill-btn" onclick="setQuickCapital(30000)">3万(试跑)</button>
        <button type="button" class="sec-pill-btn" onclick="setQuickCapital(50000)">5万</button>
        <button type="button" class="sec-pill-btn" onclick="setQuickCapital(100000)">10万</button>
        <button type="button" class="sec-pill-btn" onclick="setQuickCapital(200000)">20万</button>
        <button type="button" class="sec-pill-btn" onclick="setQuickCapital(500000)">50万</button>
      </div>
      <div id="capModeCards"></div>
      <label class="chk-row" style="border-bottom:none;">
        <input type="checkbox" id="chkStreakCut" checked onchange="renderCapitalModalPreview()">
        <span><b>🛡️ 开启 3 连亏自动半仓熔断</b>（实盘连续止损 3 笔自动仓位砍半，赢 1 笔恢复）</span>
      </label>
      <div id="capStreakStatus" style="font-size:11.5px;color:#475569;margin-bottom:8px;"></div>
      <div class="modal-actions">
        <button type="button" class="btn btn-gray" onclick="closeModal('capitalModal')">取消</button>
        <button type="button" class="btn btn-primary" onclick="saveCapitalSettings()">💾 保存并生效</button>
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
const HUB_CACHE_KEY = "DWL_HUB_CACHE_V1";
const IND_CACHE_KEY = "DWL_IND_MAP_V1";
const LOCAL_CALC_CACHE_KEY = "DWL_LOCAL_CALC_V1";
const ANN_CACHE_KEY = "DWL_ANN_MINE_V2";
const PROF_CACHE_KEY = "DWL_PROFILE_CACHE_V1";
const HOLD_CACHE_KEY = "DWL_HOLDINGS_V2";
const LEDGER_CACHE_KEY = "DWL_TRADE_LEDGER_V1";
const OLD_HOLD_KEY = "DWL_HOLDINGS_V1";
const RETURN_MODAL_KEY = "DWL_RETURN_MODAL_V1";
try {
  localStorage.removeItem("DWL_LW_CACHE_V1");
  localStorage.removeItem("DWL_LW_CACHE_V2");
  localStorage.removeItem("DWL_LW_CACHE_V3");
  localStorage.removeItem("DWL_ANN_MINE_V1");
} catch (_) {}
const POOL_MIN_TOTAL_SCORE = {
  LOW_QI: 56,
  DI_TO_QI: 56,
  KW_RES: 58,
  BOX_BREAK: 58,
  DRAGON: 65,
  COIL_PREP: 46,
};
const ENGINE_CN = {
  LOW_QI: "👑低灯启",
  DI_TO_QI: "🔥底→启",
  KW_RES: "⚡提纯共振",
  BOX_BREAK: "箱体倍阳",
  DRAGON: "低位龙头",
  COIL_PREP: "蓄势预备",
  DIAG: "自选体检",
};
const KW_GLOSSARY = {
  "低灯启": "低灯启 = V15.7全场头牌！0~4灯低位拐点 + 2~3图提纯[启]共振(筹峰<=15/光头实体>=4%)，2年双半场盲测卖10均益+1.92%(连亏仅4次)",
  "底→启": "底→启接力 = V15.6波段耐力冠军！前1~5日出2~3图[底]后接力[启]，盲测卖7胜率65.0%、状态机均益+1.38%，浮盈无差词可保本留T+3",

  "箱体倍阳": "箱体倍阳 = V14第一主力！前20日振幅压紧<=14.5%+均线粘合洗净浮筹，首根1.65~4.2倍量中阳破箱顶（未涨停），次日回踩-1.5%绿盘低吸，完整2年双半场稳赢",
  "强板": "强板 = V14第二梯队主力！低位首/二板+五灯以上共振，须经老王明暗双入/真暗吸终审，严禁红盘追高",
  "突": "突 = 底部/平台蓄势整理后的第一根放量突破阳线（须技分>=54+换手>=1.5%+老王终审）",
  "攻": "攻 = 筹码锁仓后的右侧加速拉升阳线（须技分>=54+老王终审）",
  "推": "推 = 连续小碎步温和放量推升，主力控盘稳（须技分>=54+老王终审）",
  "吸": "吸 = 强势股缩量回踩5日线健康洗盘，适合次日绿盘低吸",
  "准龙": "准龙 = 盘中光头逼近涨停强攻标的，破分时均价立刻放弃",
  "逆势龙": "逆势龙 = 弱势盘面3图/6灯+老王双入真龙活口，须严控仓位",
  "箱体蓄势": "箱体蓄势 = V14.1独立预备池！20日箱体振幅压紧<=14.5%+均线粘合+多灯/VCP蓄势，严禁在底部做小T，只盯箱顶点火价（放量站上自动晋升箱体倍阳）与箱底红线（跌破自动淘汰）",
};
const SECTOR_ALIAS_GROUPS = [
  ["房地产", "房地产开发", "房地产服务"],
  ["白酒", "酿酒行业", "酿酒"],
  ["煤炭", "煤炭开采", "煤炭开采加工", "煤炭行业", "焦炭"],
  ["电池", "能源金属", "锂电池", "新能源"],
  ["元件", "电子元件", "消费电子", "光学光电子", "半导体", "电子"],
  ["电力", "电力行业", "公用事业", "电网设备"],
  ["银行", "国有大型银行", "股份制银行", "城商行"],
  ["工业金属", "小金属", "有色金属", "贵金属", "金属新材料"],
  ["通信设备", "通信服务", "通讯行业", "通信"],
  ["计算机设备", "计算机应用", "IT服务", "软件开发", "互联网服务"],
  ["文化传媒", "影视院线", "传媒", "游戏", "广告营销"],
  ["证券", "多元金融", "保险", "券商"],
  ["医疗服务", "医药商业", "化学制药", "生物制品", "中药", "医疗器械"],
  ["通用设备", "专用设备", "机械设备", "自动化设备", "工程机械"],
  ["汽车整车", "汽车零部件", "汽车服务", "交运设备"],
  ["化学制品", "化学原料", "农化制品", "塑料", "化工"],
  ["油气开采", "石油行业", "石油石化", "燃气"],
  ["军工", "航天航空", "国防军工", "船舶制造"],
];
const US_SECTOR_MAP = {
  "AI算力": ["通信设备", "计算机设备", "IT服务", "软件开发", "元件", "半导体", "电子"],
  "半导体": ["半导体", "元件", "电子元件", "消费电子", "光学光电子", "电子"],
  "石油": ["油气开采", "石油行业", "石油石化", "油服工程", "燃气"],
  "黄金": ["贵金属", "工业金属", "有色金属", "小金属"],
  "军工": ["军工", "航天航空", "国防军工", "船舶制造"],
  "游戏": ["游戏", "文化传媒", "传媒", "影视院线", "互联网服务"],
};
// 近 15 天公告扫雷 + 正面催化关键词
const ANN_MINE_RE = /减持|立案|警示|预亏|问询|解禁|质押|退市|违约|处罚|违规|冻结|诉讼|亏损/;
const ANN_POS_RE = /预增|扭亏|大幅增长|中标|重大合同|回购|增持|战略合作/;
const ANN_TTL_MS = 12 * 3600 * 1000;
const RR_WEAK_MOM = 1.20;
const RR_NORMAL_OK = 0.75;
const HARD_RES_WARN_PCT = 2.0;
const FEATURED_MIN_SCORE = 66;
const V14_MIN_TECH_SCORE = 50;
const V156_ELITE_POOLS = ["LOW_QI", "DI_TO_QI", "KW_RES", "BOX_BREAK"];
const LW_WARN_MINS = 60;
const LW_EXPIRE_MINS = 90;
const TECH_WARN_MINS = 45;
const SCAN_WARN_MINS = 60;
const IND_TTL_MS = 30 * 86400 * 1000;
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
let INTRADAY_CHART_INST = null;
let INTRADAY_DATA_CACHE = {};
let ZOOM_CHART_INST = null;
let ZOOM_OPEN_KEY = "";
let ZOOM_TOGGLE_TS = 0;
let OPEN_CHART_CODE = null;
let PROTECT_MODAL_CODE = "";
let PENDING_TABLE_RENDER = false;
let MODAL_TAB = "brief";
let VIEW_TAB = "t1_buy";
let DRAWER_SUB = "all";
let USER_CHOSE_TAB = false;
const ELITE_MIN_VERIFIED_SCORE = 75;
const MIN_ACTIVE_TURNOVER = 1.2;

// ==================== V17.0 终极定版引擎（5毒瘤硬锁 · 三档顶配模式 · 本金算钱 · 全池人民币盈亏透视） ====================
const V17_MODE_KEY = "DWL_V17_MODE_V1";
const V17_CAP_KEY = "DWL_V17_CAPITAL_V1";
const V17_STREAK_CUT_KEY = "DWL_V17_STREAK_CUT_V1";

const V17_MODES = {
  M7_S7: {
    key: "M7_S7", shortBtn: "🛡️ V17稳健·卖7T5",
    title: "🛡️ V17.0 稳健高胜率（M7纯-1.5%低吸 + 对称卖7·T+5）",
    buyMode: "M7", sellMode: "SELL7_T5", sWeight: 0.45, aWeight: 0.25, subWeight: 0.15,
    cagrPct: 23.54, maxDdPct: 2.10, winPct: 73.2, trades2y: 41, fourHalfOk: true,
    desc: "2年4/4半年度全正、最大回撤仅-2.1%、信号胜率82.2%（S级88.1%），最稳健默认首选"
  },
  M8_S7: {
    key: "M8_S7", shortBtn: "🏆 V17防踏空·M8双枪",
    title: "🏆 V17.0 防踏空双枪（S级平低开买半+低吸补半 / A级低吸 + 卖7·T+5）",
    buyMode: "M8", sellMode: "SELL7_T5", sWeight: 0.45, aWeight: 0.25, subWeight: 0.15,
    cagrPct: 27.11, maxDdPct: 3.08, winPct: 71.9, trades2y: 64, fourHalfOk: false,
    desc: "专治S级次日直接向上踏空！S级09:45站稳先买半、踩-1.5%补半；盈利月高达15/20"
  },
  M7_S10: {
    key: "M7_S10", shortBtn: "👑 V17收益·卖10T5",
    title: "👑 V17.0 收益冲刺（M7纯-1.5%低吸 + 对称卖10·T+5）",
    buyMode: "M7", sellMode: "SELL10_T5", sWeight: 0.45, aWeight: 0.25, subWeight: 0.15,
    cagrPct: 32.66, maxDdPct: 2.10, winPct: 63.4, trades2y: 41, fourHalfOk: true,
    desc: "全仓吃主升大肉（冲+2.5%抬保本/+6%锁+5%/T+5清），年化+32.7%、年化/回撤高达15.5倍"
  }
};
const V17_MODE_ORDER = ["M7_S7", "M8_S7", "M7_S10"];

let V17_MODE = (() => {
  try {
    const v = localStorage.getItem(V17_MODE_KEY);
    return (v && V17_MODES[v]) ? v : "M7_S7";
  } catch (_) { return "M7_S7"; }
})();
let USER_CAPITAL = (() => {
  try {
    const v = parseFloat(localStorage.getItem(V17_CAP_KEY) || "100000");
    return (!isNaN(v) && v >= 5000) ? v : 100000;
  } catch (_) { return 100000; }
})();
let STREAK_CUT_ON = (() => {
  try {
    const v = localStorage.getItem(V17_STREAK_CUT_KEY);
    return v === null ? true : (v === "1");
  } catch (_) { return true; }
})();
let MODAL_SELECTED_MODE = V17_MODE;
let HIGH_WIN_MODE = true;

function getV17ModeObj() { return V17_MODES[V17_MODE] || V17_MODES.M7_S7; }
function isV17Sell7() { return getV17ModeObj().sellMode === "SELL7_T5"; }
function isV17M8() { return getV17ModeObj().buyMode === "M8"; }

function getRecentConsecLossesJs() {
  const fromState = Number(STATE.recent_consec_losses || 0);
  const ledger = getLedgerCache();
  let fromLoc = 0;
  for (let i = 0; i < ledger.length; i++) {
    if (Number(ledger[i].net_pct || 0) <= 0) fromLoc++;
    else break;
  }
  return Math.max(fromState, fromLoc);
}

function getEffectiveStreakMultJs() {
  return (STREAK_CUT_ON && getRecentConsecLossesJs() >= 3) ? 0.5 : 1.0;
}

function isEffectiveFreezeJs(mb) {
  if (!mb || !mb.total) return false;
  const upR = Number(mb.up_ratio);
  if (!isNaN(upR) && upR >= 45.0) return false; // 涨>=45%绝不是多头冰点（彻底修正旧缓存15跌停误杀大暖盘Bug）
  if (!isNaN(upR) && upR < 28.0) return true;
  return Boolean(mb.is_freeze);
}

function isFullGreenMarketJs() {
  const shSt = getLiveShBull20();
  const mb = STATE.market_breadth || {};
  const scis = getMarketScissorState();
  const ma3Val = mb.ma3_up_ratio != null ? Number(mb.ma3_up_ratio) : (mb.up_ratio != null ? Number(mb.up_ratio) : null);
  return Boolean(shSt.bull20 && !mb.is_diverge && !isEffectiveFreezeJs(mb) && !scis.active && (ma3Val == null || ma3Val >= 45.0));
}

function getMarketLockReasonJs() {
  const nowP = getBjPartsNow();
  const shSt = getLiveShBull20();
  const mb = STATE.market_breadth || {};
  const scis = getMarketScissorState();
  const ma3Val = mb.ma3_up_ratio != null ? Number(mb.ma3_up_ratio) : (mb.up_ratio != null ? Number(mb.up_ratio) : null);
  const reasons = [];
  if (!shSt.bull20) reasons.push(`上证破20日线(${shSt.ma20.toFixed(0)})`);
  if (mb.is_diverge) reasons.push(`分化绞肉市(涨${mb.up_ratio}%)`);
  else if (isEffectiveFreezeJs(mb)) reasons.push(`多头冰点(涨${mb.up_ratio}%)`);
  if (scis.active) reasons.push("权重护盘剪刀差");
  if (ma3Val != null && ma3Val < 45.0) reasons.push(`3日广度均${ma3Val.toFixed(1)}%<45%`);
  if (nowP.dow === 5) reasons.push("周五禁开新仓(防周末雷)");
  return reasons;
}

function calcHoldTradeDaysJs(r) {
  if (!r || !isRowHold(r)) return 0;
  if (r.hold_trade_days != null && !isNaN(Number(r.hold_trade_days))) return Math.max(0, Number(r.hold_trade_days));
  const hd = String(r.hold_date || "").trim();
  const curD = getEffectiveTradeDate() || getBjPartsNow().dateStr;
  if (!hd || !curD || hd >= curD) return 0;
  const d0 = Date.parse(hd), d1 = Date.parse(curD);
  if (isNaN(d0) || isNaN(d1) || d1 <= d0) return 0;
  let td = 0;
  for (let t = d0 + 86400000; t <= d1; t += 86400000) {
    const dow = new Date(t).getUTCDay();
    if (dow >= 1 && dow <= 5) td++;
  }
  return td;
}

function fmtRmbShort(v, withSign=false) {
  const n = Math.round(Number(v || 0));
  const sign = withSign ? (n > 0 ? "+" : (n < 0 ? "-" : "")) : (n < 0 ? "-" : "");
  return `${sign}¥${Math.abs(n).toLocaleString()}`;
}

function classifyV17Stock(r) {
  const pt = normalizePoolTypeJs(r && r.pool_type);
  const ln = Number(r && r.lights || 0);
  const vr5 = (r && r.vol_ratio5 != null && !isNaN(Number(r.vol_ratio5))) ? Number(r.vol_ratio5) : null;
  const boardCnt = Number(r && r.board_cnt || 0);
  const g60 = Number(r && r.gain60 || 0);
  const isT1 = isT1DipWatchRow(r);
  const mktLocks = getMarketLockReasonJs();
  const poisons = [];

  if (r.is_loss) poisons.push("业绩亏损股");
  if (r.has_fatal_risk) poisons.push("排雷红牌");
  if (r._annMine && r._annMine.hit) poisons.push("公告雷");
  if (r._newsAlert && r._newsAlert.kind === "black_swan") poisons.push("突发黑天鹅");
  const mpW = parseToWan(r.lw_mingpan), apW = parseToWan(r.lw_anpan);
  if (!isNaN(mpW) && !isNaN(apW) && mpW > 0 && apW < 0) poisons.push("老王明拉暗砸");
  if (vr5 !== null && vr5 > 3.0) poisons.push(`爆天量(${vr5.toFixed(1)}x>3x)`);

  // 彻底拆分「股票本身质量」与「今日市场/周五时间暂锁」：绝不把 S/A 极品在周五误标成倒亏毒瘤！
  let tier = "WEAK", tierLabel = "📦 非双核观察(不做主买)", baseWeight = 0, histWin = 50.0, histEvS7 = 0.25, histEvS10 = 0.45;
  let blockExplain = "";
  const isDualForm = (pt === "LOW_QI" || pt === "DI_TO_QI");

  if (isDualForm) {
    if (ln <= 2) poisons.push(`${ln}灯极弱(0~2灯禁买)`);
    else if (pt === "DI_TO_QI" && ln >= 6) poisons.push("6灯过热底→启(禁追)");
    else if (pt === "LOW_QI" && ln > 4) poisons.push(`${ln}灯非低灯`);

    if (poisons.length === 0) {
      if (pt === "LOW_QI" && ln >= 3 && ln <= 4) {
        tier = "S"; tierLabel = mktLocks.length ? "👑 S级极品(今日暂锁)" : "👑 S级·3~4灯启";
        baseWeight = getV17ModeObj().sWeight;
        histWin = 88.1; histEvS7 = 3.08; histEvS10 = 3.99;
      } else {
        tier = "A"; tierLabel = mktLocks.length ? "🔥 A级主力(今日暂锁)" : "🔥 A级·3~5灯底→启";
        baseWeight = getV17ModeObj().aWeight;
        histWin = 80.0; histEvS7 = 1.96; histEvS10 = 2.28;
      }
      if (mktLocks.length) blockExplain = `股票本身是优质双核，但触发今日大盘/时间红锁（${mktLocks.join(" + ")}），下个合格交易日再买`;
    } else {
      tier = "POISON";
      tierLabel = `🚫 毒瘤禁买(${poisons[0]})`;
      blockExplain = `虽然出了启动字，但命中 V17 硬伤【${poisons.join(" / ")}】，2年实测胜率偏低或倒亏，严禁买进`;
      histWin = ln <= 2 ? 0.0 : 40.0;
      histEvS7 = ln <= 2 ? -3.74 : -0.80;
      histEvS10 = ln <= 2 ? -3.74 : -0.60;
    }
  } else if (boardCnt === 2 && g60 <= 35.0 && poisons.length === 0) {
    tier = "SUB_ZT2"; tierLabel = mktLocks.length ? "⚡ 低位二连板(今日暂锁)" : "⚡ 副攻·低位二连板";
    baseWeight = getV17ModeObj().subWeight;
    histWin = 53.2; histEvS7 = 2.88; histEvS10 = 2.81;
    if (mktLocks.length) blockExplain = `今日触发时间/天气锁（${mktLocks.join(" + ")}），暂不开新仓`;
  } else if (poisons.length > 0) {
    tier = "POISON";
    tierLabel = `🚫 排雷/亏损禁买(${poisons[0]})`;
    blockExplain = `命中一票否决硬伤【${poisons.join(" / ")}】，即使分数高也坚决不碰`;
    histWin = 30.0; histEvS7 = -1.80; histEvS10 = -2.10;
  } else {
    tier = "WEAK";
    if (r.is_zt) {
      tierLabel = "⚪ 涨停首板/无双核(不做主买)";
      blockExplain = "分数高是因为涨停6灯+老王大额流入，但没命中 V17 双核（3~4灯启/3~5灯底→启）；V17.2实测低位首板会拉低总收益并放大3倍回撤，故仅观望";
      histWin = 54.0; histEvS7 = 0.41; histEvS10 = 0.45;
    } else if (pt === "BOX_BREAK") {
      tierLabel = "📦 箱体倍阳(观察·不主买)";
      blockExplain = "属于普通箱体形态，裸K胜率偏低（已入暗盘复活对照池观察），不占 S/A 主战资金";
      histWin = 48.5; histEvS7 = 0.27; histEvS10 = 0.45;
    } else if (pt === "KW_RES") {
      tierLabel = `⚡ 提纯[${r.hit_word || "共振"}](暗盘观察)`;
      blockExplain = "非核心「低灯启/底→启」形态，已移入暗盘复活对照池盲测，不做主买";
      histWin = 55.0; histEvS7 = 0.26; histEvS10 = 0.38;
    } else if (pt === "DRAGON") {
      tierLabel = "🐉 低位首板龙头(高波动观察)";
      blockExplain = "低位首板波动大、连亏可达7次，V17.2实测叠加后反而少赚钱，不做主买";
      histWin = 54.0; histEvS7 = 0.41; histEvS10 = 0.45;
    } else if (pt === "COIL_PREP") {
      tierLabel = "🔭 蓄势预备(未点火)";
      blockExplain = "还在横盘箱体里憋招，未放量突破箱顶前不提前买";
      histWin = 0; histEvS7 = 0; histEvS10 = 0;
    } else {
      tierLabel = "🔎 普通观察(无王牌信号)";
      blockExplain = "分数高是基础健康分+老王资金加分，但未触发 V17 双核启动信号，不做主买";
      histWin = 45.0; histEvS7 = 0.10; histEvS10 = 0.10;
    }
  }

  const lwPass = isT1 ? (isVerifiedLwPassJs(r, true) || isVerifiedLwPassJs(r, false)) : isVerifiedLwPassJs(r, false);
  const hasLwAny = hasAnyLwValueJs(r) || (isT1 && (r.signal_lw_mp != null || r.signal_lw_ap != null));
  const mktBlocked = mktLocks.length > 0;
  const stockQualified = (tier === "S" || tier === "A" || tier === "SUB_ZT2");
  const pausedByMarket = stockQualified && mktBlocked;
  const canTrade = stockQualified && !mktBlocked;

  const streakMult = getEffectiveStreakMultJs();
  const realWeight = stockQualified ? (baseWeight * streakMult) : 0;
  const trialBudget = stockQualified ? Math.round(USER_CAPITAL * realWeight) : Math.min(20000, Math.round(USER_CAPITAL * 0.20));
  const z = (r._pa && r._pa.z) ? r._pa.z : getLiveZones(r);
  const refPx = (isRowHold(r) && Number(r.hold_cost || 0) > 0)
    ? Number(r.hold_cost)
    : (Number(z.dip_px || 0) > 0 ? Number(z.dip_px) : Number(r.price || 0));
  const lots = (refPx > 0 && trialBudget > 0) ? Math.floor(trialBudget / (refPx * 100)) : 0;
  const shares = lots * 100;
  const actualAmt = (shares > 0 && refPx > 0) ? Math.round(shares * refPx) : trialBudget;
  const useSell7 = isV17Sell7();
  const winLoRmb = Math.round(actualAmt * 0.048);
  const winHiRmb = Math.round(actualAmt * (useSell7 ? 0.068 : 0.085));
  const stopLossRmb = -Math.round(actualAmt * 0.047);
  const evPct = useSell7 ? histEvS7 : histEvS10;
  const expRmb = Math.round(actualAmt * (evPct / 100.0));
  const halfShares = Math.floor((shares / 2) / 100) * 100;

  return {
    tier, tierLabel, stockQualified, pausedByMarket, canTrade, mktBlocked, mktLocks, poisons, blockExplain,
    lwPass, hasLwAny, streakCutActive: streakMult < 1.0,
    weightPct: Math.round(realWeight * 100),
    isTrial: !stockQualified,
    budgetRmb: actualAmt, shares, halfShares, refPx,
    winLoRmb, winHiRmb, stopLossRmb, expRmb, histWin, evPct,
  };
}


function formatRedTagDetailJs(s) {
  if (!s) return "盘面触发逃顶/风控预警";
  const reasons = Array.isArray(s.bad_red_reasons) ? s.bad_red_reasons.filter(Boolean) : [];
  if (reasons.length) return reasons.join("；");
  const tags = Array.isArray(s.bad_red_tags) ? s.bad_red_tags : [];
  const vwapHold = (s.vwap_hold !== false);
  const vr5 = s.vol_ratio5 != null ? Number(s.vol_ratio5) : null;
  const parts = [];
  if (tags.includes("雷")) {
    parts.push(`【雷】${!vwapHold ? "早盘冲高放量回落且压在分时均价下方(派发嫌疑)" : (vr5 && vr5 >= 3.0 ? `放巨量(${vr5.toFixed(1)}x)滞涨回落` : "盘面放量滞涨/高位派发预警")}`);
  }
  if (tags.includes("落")) parts.push("【落】高位获利盘放量派发/顶背离");
  if (tags.includes("破")) parts.push("【破】放量收阴有效跌破生命线/资金破零轴");
  if (!parts.length && s.has_fatal_risk) parts.push("盘面触发风控排雷信号");
  return parts.join("；") || "盘面触发逃顶预警";
}

function getStockFailReasonsJs(r) {
  const out = { stockFails: [], intradayFails: [], mktLocks: getMarketLockReasonJs(), needLwOnly: false, hasHardFail: false, isPrep: false };
  if (!r) return out;
  const pt = normalizePoolTypeJs(r.pool_type);
  const pa = r._pa || evaluatePriceAction(r, getLiveTimeContext());
  const z = pa.z;
  const isT1 = isT1DipWatchRow(r);
  const ln = Number(r.lights || 0);
  const vr5 = (r.vol_ratio5 != null && !isNaN(Number(r.vol_ratio5))) ? Number(r.vol_ratio5) : null;
  const boardCnt = Number(r.board_cnt || 0);
  const g60 = Number(r.gain60 || 0);
  const redTags = Array.isArray(r.bad_red_tags) ? r.bad_red_tags : [];

  if (pt === "COIL_PREP") {
    out.isPrep = true;
    out.stockFails.push({ code: "PREP", cls: "prep", short: "🔭 蓄势预备未点火", detail: `还在20日箱体内蓄势，放量站稳箱顶 ${z.trigger_price.toFixed(2)} 再晋升` });
    return out;
  }

  // 1) 硬排雷与5毒瘤（股票本身硬伤）
  if (r.is_loss) out.stockFails.push({ code: "LOSS", cls: "bad", short: "❌ 业绩亏损股", detail: `PE=${r.pe_ttm ?? "负"}为亏损股，V17铁律一票否决` });
  if (r._annMine && r._annMine.hit) out.stockFails.push({ code: "ANN_MINE", cls: "bad", short: `💣 公告雷[${r._annMine.kw}]`, detail: `近15天公告命中【${r._annMine.kw}】：${r._annMine.title || ""}` });
  if (r._newsAlert && r._newsAlert.kind === "black_swan") out.stockFails.push({ code: "NEWS_SWAN", cls: "bad", short: `🦢 黑天鹅[${r._newsAlert.kw || "利空"}]`, detail: `7×24快讯命中突发黑天鹅：${r._newsAlert.title || ""}` });

  const isDual = (pt === "LOW_QI" || pt === "DI_TO_QI");
  const isSubZt2 = (boardCnt === 2 && g60 <= 35.0);
  if (!isDual && !isSubZt2) {
    const pNm = r.is_zt ? "涨停首板/无双核" : (pt === "BOX_BREAK" ? "箱体倍阳(观察)" : (pt === "KW_RES" ? `提纯[${r.hit_word || "共振"}](暗盘观察)` : (pt === "DRAGON" ? "低位首板龙头(观察)" : "普通观察/无王牌信号")));
    out.stockFails.push({ code: "NON_DUAL", cls: "bad", short: `❌ 非V17双核(${pNm})`, detail: `未命中 V17 主战双核（👑3~4灯启 / 🔥3~5灯底→启）` });
  } else if (isDual) {
    if (ln <= 2) out.stockFails.push({ code: "LIGHT_WEAK", cls: "bad", short: `❌ ${ln}灯极弱(0~2灯禁)`, detail: `仅亮 ${ln} 盏灯，0~2灯极弱区接飞刀胜率极低` });
    else if (pt === "DI_TO_QI" && ln >= 6) out.stockFails.push({ code: "LIGHT_HOT", cls: "bad", short: "❌ 6灯过热底→启", detail: "已6灯全亮过热，底→启6灯次日追高易挨砸" });
    else if (pt === "LOW_QI" && ln > 4) out.stockFails.push({ code: "LIGHT_HIGH", cls: "bad", short: `❌ ${ln}灯非低灯启`, detail: `已亮 ${ln} 灯超出 3~4 灯黄金启动区` });
    if (vr5 !== null && vr5 > 3.0) out.stockFails.push({ code: "OVER_VOL", cls: "bad", short: `❌ 爆天量(${vr5.toFixed(1)}x>3x)`, detail: `5日量比 ${vr5.toFixed(1)}x 超出 3.0x 安全带，爆天量易次日派发` });
  }

  if (r.has_fatal_risk || redTags.length > 0) {
    out.stockFails.push({ code: "RED_TAG", cls: "bad", short: `❌ 盘面红牌【${redTags.join("/") || "雷"}】`, detail: formatRedTagDetailJs(r) });
  }

  // 2) 老王验资核查（明确区分「未验老王」vs「老王明拉暗砸」vs「老王净流出/不达标」！）
  const hasTodayLw = hasAnyLwValueJs(r);
  const hasSigLw = isT1 && ((r.signal_lw_mp != null && String(r.signal_lw_mp).trim() !== "") || (r.signal_lw_ap != null && String(r.signal_lw_ap).trim() !== ""));
  const mpRaw = hasTodayLw ? r.lw_mingpan : (hasSigLw ? r.signal_lw_mp : null);
  const apRaw = hasTodayLw ? r.lw_anpan : (hasSigLw ? r.signal_lw_ap : null);
  const mpW = parseToWan(mpRaw), apW = parseToWan(apRaw);
  const hasAnyLw = !isNaN(mpW) || !isNaN(apW);
  if (!hasAnyLw) {
    out.stockFails.push({ code: "NEED_LW", cls: "wait", short: "⏳ 未验老王", detail: "尚未经老王明暗盘验资，点「⚡验老王」通过后自动升入可买/新选池" });
  } else if (hasTodayLw && r._lwExp && !hasSigLw) {
    out.stockFails.push({ code: "LW_EXP", cls: "wait", short: "⏳ 老王已过期", detail: "老王资金数据已过期，需重新点「⚡验老王」复验" });
  } else {
    const m = isNaN(mpW) ? 0 : mpW, a = isNaN(apW) ? 0 : apW, tot = m + a;
    if (m > 0 && a < 0) {
      out.stockFails.push({ code: "LW_TRAP", cls: "bad", short: "❌ 老王明拉暗砸", detail: `明盘拉升 ${fmtWanTextPlain(m)}、暗盘偷跑 ${fmtWanTextPlain(a)}，典型诱多出货` });
    } else {
      const lwOk = a > 0 && ((m > 0) || (tot >= 0) || (a >= Math.abs(m) * 0.55));
      if (!lwOk) {
        if (tot < 0) out.stockFails.push({ code: "LW_OUT", cls: "bad", short: `❌ 老王净流出(${fmtWanTextPlain(tot)})`, detail: `老王明 ${fmtWanTextPlain(m)} / 暗 ${fmtWanTextPlain(a)}，大资金净流出不符合买进条件` });
        else out.stockFails.push({ code: "LW_WEAK", cls: "bad", short: "❌ 老王暗盘未达标", detail: `老王明 ${fmtWanTextPlain(m)} / 暗 ${fmtWanTextPlain(a)}，未达到明暗双入或真明砸暗吸门槛` });
      }
    }
  }

  // 3) 综合分 & 流动性 & 过期核查
  const rk = isT1 ? getT1FrozenScoreJs(r) : Number(r.rank_score ?? r.focus_score ?? 0);
  if (hasAnyLw && !isT1 && rk < ELITE_MIN_VERIFIED_SCORE) {
    out.stockFails.push({ code: "SCORE_LOW", cls: "bad", short: `❌ 综合分${rk}<75分`, detail: `验资后综合分 ${rk} 分低于 75 分精选红线` });
  }
  const ctx = getLiveTimeContext();
  const estHsl = (ctx.isLive && ctx.volRatio > 0.08) ? (Number(r.hsl || 0) / ctx.volRatio) : Number(r.hsl || 0);
  if (!r.is_zt && Number(r.hsl || 0) > 0 && estHsl < MIN_ACTIVE_TURNOVER) {
    out.stockFails.push({ code: "DEAD_TURN", cls: "bad", short: `❌ 换手${estHsl.toFixed(1)}%<1.2%死水`, detail: `预估日换手低于 1.2%，缺乏资金活跃度` });
  }
  const refD = getEffectiveTradeDate() || STATE.trade_date || "";
  const sigD = String(r.signal_date || r.added_date || "");
  if (refD && sigD && sigD < refD && !isT1 && !isRowManualOrSmart(r) && !isRowHold(r)) {
    out.stockFails.push({ code: "SIG_EXP", cls: "bad", short: "🗑️ 信号已过期", detail: `信号日(${sigD})已过 T+1 窗口，过期待清理` });
  }

  // 4) 盘中实时风控熔断（独立列明：专解「之前有买点、盘中走坏后为什么没了」！）
  if (pa.state === "BELOW_STOP") out.intradayFails.push({ code: "INTRA_STOP", cls: "bad", short: "🛑 破-4.5%止损线", detail: pa.fuseReason });
  else if (pa.state === "T1_HIGH_OPEN") out.intradayFails.push({ code: "INTRA_HIGH_OPEN", cls: "bad", short: "🛑 高开>+1%超窗", detail: pa.shortDesc });
  else if (pa.state === "T1_NUKE_SKIP") out.intradayFails.push({ code: "INTRA_NUKE", cls: "bad", short: "🛑 低开<-3%核按", detail: pa.shortDesc });
  else if (pa.state === "FAKE_BO") out.intradayFails.push({ code: "INTRA_FAKE_BO", cls: "bad", short: "🛑 盘中假突破", detail: pa.fuseReason });
  else if (pa.state === "LONG_SHD_TRAP") out.intradayFails.push({ code: "INTRA_SHD", cls: "bad", short: "🛑 盘中冲高回落长上影", detail: pa.fuseReason });
  if (r._wash && r._wash.isTrueDump) {
    out.intradayFails.push({ code: "INTRA_DUMP", cls: "bad", short: `🛑 分时出货(破均价${r._wash.belowVwapMins}分)`, detail: r._wash.title });
  }

  const hardCodes = out.stockFails.filter(x => x.code !== "NEED_LW" && x.code !== "LW_EXP");
  out.hasHardFail = hardCodes.length > 0;
  out.needLwOnly = (!out.hasHardFail) && out.stockFails.some(x => x.code === "NEED_LW" || x.code === "LW_EXP");
  return out;
}

function getUnifiedStockVerdictJs(s) {
  const ctx = getLiveTimeContext();
  const pa = s._pa || evaluatePriceAction(s, ctx);
  const z = pa.z;
  const h = isRowHold(s) ? (s._hold || evaluateHoldingAlert(s, pa)) : null;
  const v = s._v17 || classifyV17Stock(s);
  const fr = getStockFailReasonsJs(s);
  const useS7 = isV17Sell7();
  const useM8 = isV17M8();
  const isT1 = isT1DipWatchRow(s);
  const price = Number(s.price || 0);
  const redTags = Array.isArray(s.bad_red_tags) ? s.bad_red_tags : [];
  const redDetail = formatRedTagDetailJs(s);

  // ==================== A. 持仓统一裁决（绝不再把浮盈+5%亮红牌【雷】误写成“已破-4.5%止损线”！） ====================
  if (h) {
    const hd = calcHoldTradeDaysJs(s);
    const stop45 = h.cost * 0.955;
    const bePx = h.effBreakeven || (h.cost * 1.002);
    const split30 = h.cost * 1.030;
    const tp70 = h.cost * 1.070;
    const lock5 = h.cost * 1.050;
    const isNewsSwan = Boolean(s._newsAlert && s._newsAlert.kind === "black_swan");
    const isHardStop = (!Boolean(s.is_zt)) && ((!h.halfSold && h.pnl <= -4.5) || (h.halfSold && price > 0 && price <= Math.max(stop45, bePx) && h.pnl < 0));
    const isBeStop = (!Boolean(s.is_zt)) && (h.halfSold || h.peakPnl >= 2.5) && h.pnl <= 0.2;
    const isRedOrDump = (!Boolean(s.is_zt)) && (Boolean(s.has_fatal_risk) || redTags.length > 0 || Boolean(s._wash && s._wash.isTrueDump));

    if (isNewsSwan || isHardStop) {
      const why = isNewsSwan ? `突发黑天鹅【${s._newsAlert.kw || "利空"}】` : `现价 ${price.toFixed(2)} 已跌破 -4.5% 防针硬止损线 ${stop45.toFixed(2)}`;
      return {
        kind: "HOLD_HARD_STOP", cardCls: "stop", pillCls: "stop", showRuler: true, fr,
        pillText: isNewsSwan ? "🦢 突发黑天鹅 · 立刻避险" : `🔴 破-4.5%硬止损 · 立刻卖`,
        execSell: `<b class="b-bad">立刻卖出砍仓！</b>${esc(why)}`,
        title: `🚨 触发硬止损/黑天鹅 · 立刻离场（${h.pnl >= 0 ? "+" : ""}${h.pnl.toFixed(1)}%）`,
        action: `${esc(why)}。严守 V17 保命铁律，立刻市价砍仓认错，绝不把短线扛成深套！`,
        cmdTag: "🔴立刻卖", cmdCls: "danger", cmdText: `${why} · 立刻市价离场`,
      };
    }
    if (isBeStop) {
      return {
        kind: "HOLD_BE_STOP", cardCls: "stop", pillCls: "stop", showRuler: true, fr,
        pillText: "🛡️ 触保本底线 · 平盘清仓",
        execSell: `<b class="b-bad">立刻清仓保本！</b>最高曾盈 +${h.peakPnl.toFixed(1)}%，现回吐至保本线 ${bePx.toFixed(2)}`,
        title: `🛡️ 触保本底线 · 严禁盈利变亏损（${h.pnl >= 0 ? "+" : ""}${h.pnl.toFixed(1)}%）`,
        action: `曾最高盈利 +${h.peakPnl.toFixed(1)}%，现已回吐至保本位 <b>${bePx.toFixed(2)}</b>，果断平盘清仓保住本金！`,
        cmdTag: "🛡️保本走", cmdCls: "danger", cmdText: `回吐至保本线 ${bePx.toFixed(2)} · 立刻清仓`,
      };
    }
    if (isRedOrDump && h.pnl > 0.2) {
      const warnParts = [];
      if (redTags.length > 0 || s.has_fatal_risk) warnParts.push(redDetail);
      if (s._wash && s._wash.isTrueDump) warnParts.push(`分时${s._wash.title}`);
      else if (s._wash && s._wash.belowVwapMins >= 12) warnParts.push(`压分时均价下方已${s._wash.belowVwapMins}分`);
      const lockHitNote = (h.peakPnl >= 6.0 && price <= lock5 * 1.005) ? `，且已逼近 +5% 移动锁利线(${lock5.toFixed(2)})` : "";
      const reasonStr = warnParts.join("；") || "盘面出现主力派发/滞涨迹象";
      return {
        kind: "HOLD_PROFIT_WARN", cardCls: "warn", pillCls: "sell", showRuler: true, fr,
        pillText: `🟠 浮盈遇派发【${redTags.join("/") || "分时"}】· 建议卖半锁利`,
        execSell: `<b class="b-warn">建议先卖半落袋（未破-4.5%止损）！</b>现赚 +${h.pnl.toFixed(1)}%，触发：${esc(reasonStr)}${esc(lockHitNote)}`,
        title: `🟠 浮盈遇主力派发预警 · 建议卖半锁利，余仓守保本（+${h.pnl.toFixed(1)}%）`,
        action: `<b>⚠️ 雷点说明：</b>${esc(reasonStr)}${esc(lockHitNote)}。<br><b>👉 破解“怕卖飞又怕回吐”最优解：</b>现价 ${price.toFixed(2)} 远高于 -4.5% 硬止损(${stop45.toFixed(2)})，不必恐慌全砸；建议趁高<b>先卖出一半锁定 +${h.pnl.toFixed(1)}% 利润</b>，余下一半把防守线抬到保本价 <b>${bePx.toFixed(2)}</b>（或 +5% 锁利线 <b>${lock5.toFixed(2)}</b>）——若下午放量站回分时均价拉飞你还有底仓吃肉，若继续回落破线则立刻全清，整笔稳赚不亏！`,
        cmdTag: "🟠派发预警", cmdCls: "sell", cmdText: `触发${redTags.length ? "【" + redTags.join("/") + "】" : "派发"} · 建议先卖半锁利，余半守${bePx.toFixed(2)}`,
      };
    }
    if (isRedOrDump && h.pnl <= 0.2) {
      return {
        kind: "HOLD_WEAK_WARN", cardCls: "stop", pillCls: "stop", showRuler: true, fr,
        pillText: `🔴 水下亮红牌【${redTags.join("/") || "派发"}】· 反抽优先撤`,
        execSell: `<b class="b-bad">优先反抽离场！</b>水下亏损(${h.pnl.toFixed(1)}%)且触发：${esc(redDetail)}`,
        title: `🚨 水下亮红牌预警 · 反抽无力优先撤（${h.pnl.toFixed(1)}%）`,
        action: `当前处于浮亏状态且触发【${esc(redDetail)}】，反抽分时均价无力优先离场，绝不等跌穿 -4.5% 止损线(${stop45.toFixed(2)})才动。`,
        cmdTag: "🔴红牌撤", cmdCls: "danger", cmdText: `水下亮红牌【${redTags.join("/") || "雷"}】· 反抽无力优先撤`,
      };
    }
    if (h.level === "profit" || (hd >= 5 && !s.is_zt)) {
      return {
        kind: "HOLD_TAKE_PROFIT", cardCls: "warn", pillCls: "sell", showRuler: true, fr,
        pillText: `🟠 ${h.label} · 按纪律落袋`,
        execSell: `<b class="b-warn">立刻按纪律落袋！</b>${esc(h.diagTitle || h.label)}`,
        title: `🟠 ${esc(h.diagTitle || h.label)}（${h.pnl >= 0 ? "+" : ""}${h.pnl.toFixed(1)}%）`,
        action: esc(h.diagAdvice || h.tip),
        cmdTag: hd >= 5 ? "⏰满T+5卖" : "🟠触止盈卖", cmdCls: "sell", cmdText: `${h.label} · 果断按纪律落袋`,
      };
    }
    if (s.is_zt) {
      return {
        kind: "HOLD_SAFE", cardCls: "buy", pillCls: "hold", showRuler: true, fr,
        pillText: `🚀 涨停封板 · 持股格局`,
        execSell: `已封涨停，继续格局不动（第 <b>${hd}/5</b> 天），仅炸板放量破均价才撤。`,
        title: `🚀 涨停封板 · 持股格局不动（+${h.pnl.toFixed(1)}%）`,
        action: `封板强势严禁提前卖飞，盯紧炸板且放量跌破分时均价才考虑兑现。`,
        cmdTag: "🚀涨停拿", cmdCls: "hold", cmdText: `涨停封板格局不动（第${hd}/5天）`,
      };
    }
    return {
      kind: "HOLD_SAFE", cardCls: "buy", pillCls: "hold", showRuler: true, fr,
      pillText: `🔵 持仓正常(第${hd}/5天) · 守损${stop45.toFixed(2)}`,
      execSell: `未破 <b class="b-bad">${stop45.toFixed(2)}</b> 拿满 <b>T+5</b>（第 <b>${hd}/5</b> 天，T+3浅套不乱割）`,
      title: useS7
        ? `💼 持仓正常(卖7·第${hd}/5天) · 冲 ${split30.toFixed(2)} 先卖半（${h.pnl >= 0 ? "+" : ""}${h.pnl.toFixed(1)}%）`
        : `💼 持仓正常(卖10·第${hd}/5天) · 守损 ${stop45.toFixed(2)} 不动（${h.pnl >= 0 ? "+" : ""}${h.pnl.toFixed(1)}%）`,
      action: useS7
        ? `当前未破 -4.5% 防针线(${stop45.toFixed(2)})也无派发红牌，安心拿住；冲到 <b class="b-good">${split30.toFixed(2)} 元(+3.0%)</b> 果断<b>先卖一半落袋</b>，余半保本冲 +7%(${tp70.toFixed(2)}) 或满 T+5 清！`
        : `当前未破 -4.5% 防针线(${stop45.toFixed(2)})也无派发红牌，安心拿住；冲+2.5%抬保本到 ${bePx.toFixed(2)}，冲+6%守+5%移动锁利(${lock5.toFixed(2)})，最晚 T+5 清。`,
      cmdTag: `💼持${hd}/5天`, cmdCls: "hold",
      cmdText: useS7 ? `守损${stop45.toFixed(2)} ｜ 冲${split30.toFixed(2)}(+3%)卖半 → ${tp70.toFixed(2)}或T+5清` : `守损${stop45.toFixed(2)} ｜ 冲+2.5%抬保本 → 锁${lock5.toFixed(2)}或T+5清`,
    };
  }

  // ==================== B. 非持仓统一裁决（彻底根治「上卡说暂锁、下卡说今天就能买」的打架 Bug！） ====================
  const allFailChips = [].concat(fr.stockFails, fr.intradayFails).map(x => `<span class="fail-chip ${x.cls}">${esc(x.short)}</span>`).join("");
  const allFailLines = [].concat(fr.stockFails, fr.intradayFails).map((x, idx) => `${idx + 1}. <b>${esc(x.short)}</b>：${esc(x.detail)}`).join("<br>");

  if (fr.isPrep) {
    return {
      kind: "PREP_COIL", cardCls: "warn", pillCls: "wait", showRuler: true, fr,
      failChipsHtml: allFailChips, failDetailHtml: allFailLines,
      pillText: price >= z.trigger_price ? `⚡ 触箱顶${z.trigger_price.toFixed(2)}·盯放量` : `🔭 蓄势预备·暂不买`,
      execBuy: `<b class="b-warn">🔭 蓄势预备池（暂不买）：</b>放量站稳箱顶 <b class="b-good">${z.trigger_price.toFixed(2)}</b> 再跟进，跌破箱底 <b class="b-bad">${z.box_floor.toFixed(2)}</b> 淘汰。`,
      title: `🔭 横盘蓄势预备 · 未突破箱顶前不提前买`,
      action: `主力还在20日箱体里横盘洗盘，提前买进易死耗时间。只盯两点：放量站稳箱顶 <b class="b-good">${z.trigger_price.toFixed(2)}</b> 晋升；跌破箱底 <b class="b-bad">${z.box_floor.toFixed(2)}</b> 删掉。`,
    };
  }

  if (fr.hasHardFail) {
    const hasIntraToo = fr.intradayFails.length > 0;
    const shortWhy = fr.stockFails.slice(0, 2).map(x => x.short.replace(/^[❌💣🦢🛑⏳🗑️]+\s*/, "")).join(" + ");
    return {
      kind: "REJECTED_RULES", cardCls: "stop", pillCls: "stop", showRuler: false, fr,
      failChipsHtml: allFailChips, failDetailHtml: allFailLines,
      pillText: `🚫 不符合条件 · ${shortWhy.slice(0, 14)}`,
      execBuy: `<b class="b-bad">🚫 不符合买入条件（已移入预备/待清池）：</b><br>${allFailLines}`,
      title: hasIntraToo ? `🚫 买点作废 · 不符合条件且盘中走弱` : `🚫 不符合条件 · ${esc(shortWhy)}`,
      action: `空仓直接划走别手痒！${hasIntraToo ? "日K虽可能还在均线上方，但" : ""}具体不符合项见下方红色明细；若手里已有旧仓，跌破 <b class="b-bad">${z.stop_line.toFixed(2)}</b> 坚决止损。`,
    };
  }

  if (fr.needLwOnly) {
    const shareTxt = v.shares > 0 ? `${v.shares.toLocaleString()}股(${fmtRmbShort(v.budgetRmb)})` : fmtRmbShort(v.budgetRmb);
    return {
      kind: "NEED_LW", cardCls: "warn", pillCls: "warn", showRuler: false, fr,
      failChipsHtml: allFailChips, failDetailHtml: allFailLines,
      pillText: `⏳ 未验老王 · 暂存待清池`,
      execBuy: `<b class="b-warn">⏳ 形态过关（${esc(v.tier === "S" ? "👑S级" : "🔥A级")}），但尚未经过老王验资！</b><br>👉 请先点「<b>⚡ 验老王</b>」：验证通过后自动升入可买/新选池（计划 ${shareTxt}）；不通过则留待清池明示原因。`,
      title: `⏳ 暂存待清池 · 待点「⚡验老王」终审`,
      action: `V17铁律：未验老王绝不进最终买点池！点上方「<b>💰 验老王</b>」核实主力明暗盘真假，通过后立刻解锁买点计划。`,
    };
  }

  if (fr.intradayFails.length > 0) {
    const intraShort = fr.intradayFails.map(x => x.short.replace(/^🛑\s*/, "")).join(" + ");
    return {
      kind: "INTRADAY_CANCEL", cardCls: "stop", pillCls: "stop", showRuler: false, fr,
      failChipsHtml: allFailChips, failDetailHtml: allFailLines,
      pillText: `🛑 盘中走弱熔断 · 今日买点取消`,
      execBuy: `<b class="b-bad">🛑 盘中走弱/出货熔断 · 今日买点已取消（防接飞刀）：</b><br>${allFailLines}`,
      title: `🛑 今日买点已取消 · ${esc(intraShort)}`,
      action: `日K结构虽仍在生命线之上，但今日盘中实时触发【${esc(intraShort)}】风控熔断！这是系统在帮你躲开“盲挂 -1.5% 接飞刀”的陷阱，今天严禁抄底，直接放弃！`,
    };
  }

  if (fr.mktLocks.length > 0) {
    const lockStr = fr.mktLocks.join(" + ");
    const shareTxt = v.shares > 0 ? `<b>${v.shares.toLocaleString()}股</b> (约${fmtRmbShort(v.budgetRmb)} · ${v.weightPct}%)` : fmtRmbShort(v.budgetRmb);
    return {
      kind: "LOCKED_GOOD", cardCls: "warn", pillCls: "warn", showRuler: true, fr,
      failChipsHtml: `<span class="fail-chip wait">⏳ 大盘/时间红锁：${esc(lockStr)}</span>`,
      failDetailHtml: `股票本身已通过 V17 双核 + 老王真金验资，但今日触发宏观/时间锁：<b>${esc(lockStr)}</b>`,
      pillText: `⏳ ${v.tier === "S" ? "S级极品" : "A级主力"} · ${esc((fr.mktLocks[0] || "今日暂锁").slice(0, 12))}`,
      execBuy: `<b class="b-warn">⏳ 好票遇今日红锁（${esc(lockStr)}）· 今日不开仓！</b><br>👉 股票本身是 ${esc(v.tier === "S" ? "👑S级极品" : "🔥A级主力")}（历史胜率${v.histWin}%），留待下个满血绿灯交易日 <b>09:45后</b> 回踩 <b class="b-good">${z.dip_px.toFixed(2)}</b> 买 ${shareTxt}。`,
      title: `⏳ 好票暂锁 · 今日不开仓（${esc(fr.mktLocks[0] || "大盘锁买")}）`,
      action: `股票形态与老王资金均已达标，但今天触发【<b>${esc(lockStr)}</b>】，按 V17 铁律今日管住手不新开仓！下个满血绿灯交易日 09:45 后再看 <b class="b-good">${z.dip_px.toFixed(2)}</b> 低吸机会。`,
    };
  }

  const shareTxt = v.shares > 0 ? `<b>${v.shares.toLocaleString()}股</b> (约${fmtRmbShort(v.budgetRmb)} · ${v.weightPct}%)` : fmtRmbShort(v.budgetRmb);
  if (!isT1) {
    return {
      kind: "WAIT_T0", cardCls: "buy", pillCls: "wait", showRuler: true, fr,
      failChipsHtml: "", failDetailHtml: "",
      pillText: `📋 今日新选达标 · 明早T+1买`,
      execBuy: `<b>【📋 今日新选T0已验过 · 今日不追尾盘】</b>明早自动转入「🎯今日可买T+1」，09:45后回踩 <b class="b-good">${z.dip_px.toFixed(2)}</b>(-1.5%)拐头买 ${shareTxt}。`,
      title: `📋 今日新选已达标 · 不追尾盘，明早转 T+1 买`,
      action: `V17双核形态与老王真金均已通过！2年回测尾盘抢买胜率偏低，今天先不追；明早开盘在 <b>-3%~+1%</b> 且 09:45 后回踩 <b class="b-good">${z.dip_px.toFixed(2)}</b> 缩量拐头买 ${shareTxt}。`,
    };
  }

  const openLo = (z.sig_close > 0 ? z.sig_close * 0.97 : price * 0.97).toFixed(2);
  const openHi = (z.sig_close > 0 ? z.sig_close * 1.01 : price * 1.01).toFixed(2);
  const hmNowU = getBjPartsNow().hm;
  const inEarlyBan = getLiveTimeContext().isLive && hmNowU >= (9 * 60 + 30) && hmNowU < (9 * 60 + 45);
  if (inEarlyBan) {
    return {
      kind: "WAIT_DIP_T1", cardCls: "warn", pillCls: "wait", showRuler: true, fr,
      failChipsHtml: "", failDetailHtml: "",
      pillText: `⏳ T+1假摔保护窗 · 09:45后再买`,
      execBuy: `<b>【⏳ 09:30~09:45 禁买保护窗】</b>开盘合格，09:45 后再看 <b class="b-good">${z.dip_px.toFixed(2)}</b>(-1.5%) 缩量拐头买 ${shareTxt}！`,
      title: `⏳ T+1 达标 · 09:45 前管住手躲早盘假摔`,
      action: `09:30~09:45 极易出现主力假摔洗盘，等到 09:45 后确认缩量企稳再按 <b class="b-good">${z.dip_px.toFixed(2)}</b> 买入 ${shareTxt}。`,
    };
  }
  const hitDipNow = (pa.state === "T1_DIP_HIT" || (price > 0 && price <= z.buy_hi));
  if (hitDipNow) {
    return {
      kind: "BUY_NOW", cardCls: "buy", pillCls: "buy", showRuler: true, fr,
      failChipsHtml: "", failDetailHtml: "",
      pillText: `🟢 T+1踩绿买区 · 看拐头买`,
      execBuy: `<b>【🟢 今日T+1买点触发！】</b>现价已踩进 <b class="b-good">${z.dip_px.toFixed(2)}</b>(-1.5%) 绿买区！确认连续3分钟不创新低、无放量砸盘，买 ${shareTxt}！`,
      title: `🟢 今天可买 · 已踩进 -1.5% 绿买区！`,
      action: `所有V17条件、老王资金与盘中风控全部通过！看下方分时只要<b>连续3分钟不再创新低且缩量拐头</b>，按卖一价买入 ${shareTxt}，买后立刻点「记持仓」并挂 -4.5% 止损单 ${z.stop_line.toFixed(2)}！`,
    };
  }
  if (useM8 && v.tier === "S") {
    return {
      kind: "BUY_NOW", cardCls: "buy", pillCls: "buy", showRuler: true, fr,
      failChipsHtml: "", failDetailHtml: "",
      pillText: `🏆 M8双枪 · 先买半+踩绿补`,
      execBuy: `<b>【🏆 今日T+1·S级M8防踏空双枪】</b>09:25开盘在 ${openLo}~${openHi}；09:45站稳可先买半 <b>${v.halfShares.toLocaleString()}股</b> 防直拉，回踩 <b class="b-good">${z.dip_px.toFixed(2)}</b> 补齐另半！`,
      title: `🏆 S级M8双枪 · 09:45站稳买半 + 踩 ${z.dip_px.toFixed(2)} 补半`,
      action: `S级3~4灯启且全部通过，按 M8 防踏空模式：09:45 站稳先买一半 <b>${v.halfShares.toLocaleString()}股</b> 防直接拉飞，盘中若回踩 <b class="b-good">${z.dip_px.toFixed(2)}</b> 再补另一半！`,
    };
  }
  return {
    kind: "WAIT_DIP_T1", cardCls: "buy", pillCls: "wait", showRuler: true, fr,
    failChipsHtml: "", failDetailHtml: "",
    pillText: `🎯 T+1达标 · 等回踩${z.dip_px.toFixed(2)}`,
    execBuy: `<b>【🎯 今日T+1可买·等踩-1.5%】</b>09:25开盘须在 ${openLo}~${openHi}；09:45后等回踩 <b class="b-good">${z.dip_px.toFixed(2)}</b>(-1.5%) 缩量拐头买 ${shareTxt}（不追红盘）。`,
    title: `🎯 今天就能买 · 耐心等回踩 ${z.dip_px.toFixed(2)} 再吸`,
    action: `全部V17与老王条件已通过！现在价格还没踩到 -1.5% 绿吸位 <b class="b-good">${z.dip_px.toFixed(2)}</b>，不追红盘，等踩到后连续3分钟缩量拐头再买入 ${shareTxt}。`,
  };
}

function getPoolWinTierPriorityJs(r) {
  const v = r && r._v17 ? r._v17 : null;
  if (v) {
    if (v.tier === "S") return 55;
    if (v.tier === "A") return 42;
    if (v.tier === "SUB_ZT2") return 28;
    if (v.tier === "WEAK") return 12;
    return 0;
  }
  const pt = normalizePoolTypeJs(r && r.pool_type);
  if (pt === "LOW_QI") return 40;
  if (pt === "DI_TO_QI") return 35;
  if (pt === "BOX_BREAK") return 20;
  return 8;
}

function getStockTieBreakerScoreJs(r) {
  const ptPrio = getPoolWinTierPriorityJs(r);
  const hf = r._hub || {};
  const secBonus = hf.secStatus === "top" ? 10 : (hf.clusterCnt >= 2 ? 6 : (hf.secStatus === "bot" ? -12 : 0));
  const rawAmt = Number(r.raw_amt_wan || r.amt_wan || 0);
  const mpW = parseToWan(r.lw_mingpan), apW = parseToWan(r.lw_anpan);
  const hasLw = !isNaN(mpW) || !isNaN(apW);
  const totW = hasLw ? ((isNaN(mpW) ? 0 : mpW) + (isNaN(apW) ? 0 : apW)) : 0;
  const totPct = (hasLw && rawAmt > 0) ? (totW / rawAmt * 100.0) : 0;
  const lwBonus = hasLw ? Math.max(-10, Math.min(12, totPct * 1.5)) : -4;
  const rk = isT1DipWatchRow(r) ? getT1FrozenScoreJs(r) : Number(r.rank_score || 0);
  return ptPrio + secBonus + lwBonus + (rk * 0.40);
}

function evalHighWinEligibilityJs(r) {
  if (isRowHold(r)) return { ok: true, reason: isV17Sell7() ? "持仓走🎯卖7·T+5" : "持仓走👑卖10·T+5" };
  const v = classifyV17Stock(r);
  r._v17 = v;
  if (!v.canTrade) {
    const why = v.poisons.length ? v.poisons[0] : (v.mktLocks.length ? v.mktLocks[0] : v.tierLabel);
    return { ok: false, reason: why };
  }
  if (!v.lwPass) return { ok: false, reason: "须先点⚡验老王" };
  return { ok: true, reason: `${v.tierLabel}达标` };
}

function renderV17CommandBar() {
  const el = document.getElementById("v17CommandBar");
  if (!el) return;
  const rows = STATE.rows || [];
  const m = getV17ModeObj();
  const locks = getMarketLockReasonJs();
  const holds = rows.filter(isRowHold);
  const t1Qual = rows.filter(r => isRowT1Buy(r) && r._v17 && r._v17.stockQualified);
  const t0Qual = rows.filter(r => isRowT0New(r) && r._v17 && r._v17.stockQualified);
  const consecL = getRecentConsecLossesJs();
  const capW = (USER_CAPITAL / 10000).toFixed(USER_CAPITAL % 10000 === 0 ? 0 : 1);
  const streakTxt = (STREAK_CUT_ON && consecL >= 3) ? ` · <b style="color:#dc2626;">⚠️已连亏${consecL}笔(半仓)</b>` : "";
  const useS7 = isV17Sell7();
  const useM8 = isV17M8();

  const opLines = [];
  let hasUrgentSell = false;

  // 1) 💼 持仓实时卖出/防守逐票提醒（统一口径，绝不误报未破止损）
  holds.forEach(r => {
    const h = r._hold;
    const u = getUnifiedStockVerdictJs(r);
    const hc = Number(r.hold_cost || 0);
    const px = Number(r.price || 0);
    const pnl = h ? h.pnl : (hc > 0 && px > 0 ? ((px - hc) / hc * 100.0) : 0);
    if (u.kind === "HOLD_HARD_STOP" || u.kind === "HOLD_BE_STOP" || u.kind === "HOLD_TAKE_PROFIT" || u.kind === "HOLD_PROFIT_WARN" || u.kind === "HOLD_WEAK_WARN") {
      hasUrgentSell = true;
    }
    opLines.push(`<div class="v17-op-line ${u.cmdCls || 'hold'}" onclick="openBriefModal('${esc(r.code)}')"><span><span class="v17-op-tag">${esc(u.cmdTag || '💼持股')}</span><b>${esc(r.name)}</b>(${esc(r.code)}) <b class="${pnl>=0?'up':'down'}">${pnl>=0?'+':''}${pnl.toFixed(1)}%</b></span><span>${esc(u.cmdText || '')} ▸</span></div>`);
  });

  // 2) 🎯 今日可买 T+1 实时买入提醒（同步盘中熔断与老王状态）
  t1Qual.slice(0, 4).forEach(r => {
    const v = r._v17;
    const u = getUnifiedStockVerdictJs(r);
    const z = (r._pa && r._pa.z) ? r._pa.z : getLiveZones(r);
    const shareStr = v.shares > 0 ? `${v.shares}股(${fmtRmbShort(v.budgetRmb)})` : fmtRmbShort(v.budgetRmb);
    if (u.kind === "INTRADAY_CANCEL") {
      const why = (u.fr.intradayFails[0] && u.fr.intradayFails[0].short) || "盘中走弱熔断";
      opLines.push(`<div class="v17-op-line danger" onclick="openBriefModal('${esc(r.code)}')"><span><span class="v17-op-tag">🛑买点取消</span><b>${esc(r.name)}</b></span><span>${esc(why)} · 防接飞刀今日放弃 ▸</span></div>`);
    } else if (u.kind === "LOCKED_GOOD") {
      opLines.push(`<div class="v17-op-line wait" onclick="openBriefModal('${esc(r.code)}')"><span><span class="v17-op-tag">⏳暂锁</span><b>${esc(r.name)}</b>(${v.tier==='S'?'👑S级':'🔥A级'}·胜${v.histWin}%)</span><span>今日${esc(locks[0])}不开仓 · 下交易日09:45盯${z.dip_px.toFixed(2)}买${shareStr} ▸</span></div>`);
    } else {
      const howBuy = (useM8 && v.tier === "S")
        ? `09:45站稳买半${v.halfShares}股 + 踩${z.dip_px.toFixed(2)}补半（损${z.stop_line.toFixed(2)}）`
        : `09:45后回踩${z.dip_px.toFixed(2)}(-1.5%)拐头买${shareStr}（损${z.stop_line.toFixed(2)}）`;
      opLines.push(`<div class="v17-op-line buy" onclick="openBriefModal('${esc(r.code)}')"><span><span class="v17-op-tag">🟢今日买</span><b>${esc(r.name)}</b>(${v.tier==='S'?'👑S级':'🔥A级'}·胜${v.histWin}%)</span><span>${esc(howBuy)} ▸</span></div>`);
    }
  });
  const needLwCntBar = rows.filter(isRowNeedLwInDrawer).length;
  if (needLwCntBar > 0) {
    opLines.push(`<div class="v17-op-line wait" onclick="setViewTab('drawer');setDrawerSub('need_lw')"><span><span class="v17-op-tag">⏳待验老王</span><b>${needLwCntBar} 只新选双核股暂存待清池</b></span><span>点「⚡验老王」通过后自动升入可买/新选池 ▸</span></div>`);
  }

  // 3) 若无 T+1 可买但有今日新选 T0 优质票，提示明早转 T+1
  if (!t1Qual.length && t0Qual.length) {
    t0Qual.slice(0, 2).forEach(r => {
      const v = r._v17;
      const z = (r._pa && r._pa.z) ? r._pa.z : getLiveZones(r);
      opLines.push(`<div class="v17-op-line wait" onclick="openBriefModal('${esc(r.code)}')"><span><span class="v17-op-tag">📋明早买</span><b>${esc(r.name)}</b>(${v.tier==='S'?'👑S级':'🔥A级'}·胜${v.histWin}%)</span><span>今日新选不追尾盘 · 明早自动转T+1踩${z.dip_px.toFixed(2)}买 ▸</span></div>`);
    });
  }

  let headHtml = "", barCls = "go";
  if (hasUrgentSell) {
    barCls = "sell";
    headHtml = `<span>🔔 <b>V17.2 实时买卖持仓提醒：有持仓触卖点，请立刻处理！</b></span><span class="v17-cmd-sub">本金 ${capW}万 · ${esc(m.shortBtn)}${streakTxt}</span>`;
  } else if (locks.length) {
    barCls = "lock";
    headHtml = `<span>🚫 <b>今日新开仓红锁（${esc(locks.join(" + "))}）：</b>空仓不新买，管住手！</span><span class="v17-cmd-sub">本金 ${capW}万 · ${esc(m.shortBtn)}${streakTxt}</span>`;
  } else {
    barCls = "go";
    const buyHead = t1Qual.length
      ? `🟢 <b>V17.2 满血绿灯 · 允许开仓：</b>今日 T+1 达标 <b>${t1Qual.length}</b> 只，09:45 后按下方指令买！`
      : `🟢 <b>V17.2 满血绿灯：</b>当前暂无 T+1 待买股（持仓 ${holds.length} 只正常守护中）`;
    headHtml = `<span>${buyHead}</span><span class="v17-cmd-sub">本金 ${capW}万 · ${esc(m.shortBtn)}${streakTxt}</span>`;
  }

  el.className = `v17-cmd-bar ${barCls}`;
  el.innerHTML = `<div class="v17-cmd-wrap"><div class="v17-cmd-top">${headHtml}</div>${opLines.length ? `<div class="v17-live-ops">${opLines.join("")}</div>` : ""}</div>`;
}

function updateHighWinModeBtn() {
  const m = getV17ModeObj();
  const btn = document.getElementById("btnHighWinMode");
  if (btn) {
    btn.className = "sec-pill-btn hw-on";
    btn.textContent = m.shortBtn;
  }
  const cBtn = document.getElementById("btnCapitalCfg");
  if (cBtn) {
    const capW = (USER_CAPITAL / 10000).toFixed(USER_CAPITAL % 10000 === 0 ? 0 : 1);
    cBtn.textContent = `💰 本金: ${capW}万 ▾`;
  }
  const hint = document.getElementById("vtabHintLine");
  if (hint) {
    const buyTxt = isV17M8() ? "S级09:45站稳买半+踩-1.5%补半 / A级踩-1.5%低吸" : "09:45后回踩-1.5%右侧拐头低吸";
    const sellTxt = isV17Sell7() ? "🎯卖7·T+5(+3%卖半/余半保本/+7%或T+5清)" : "👑卖10·T+5(+2.5%保本/+6%锁+5%/T+5清)";
    hint.innerHTML = `🏆 <b>${esc(m.shortBtn)}：</b>只做 👑3~4灯启(45%) + 🔥3~5灯底→启(25%) ｜ <b>买点：</b>${buyTxt} ｜ <b>卖点：</b>${sellTxt}`;
  }
  renderV17CommandBar();
}

function cycleV17Mode() {
  const idx = V17_MODE_ORDER.indexOf(V17_MODE);
  V17_MODE = V17_MODE_ORDER[(idx + 1) % V17_MODE_ORDER.length];
  try { localStorage.setItem(V17_MODE_KEY, V17_MODE); } catch (_) {}
  recomputeAndSortAll();
  updateHighWinModeBtn();
  renderTable();
  if (OPEN_CHART_CODE) updateOpenModalLiveDom();
  const m = getV17ModeObj();
  showGlobalRefresh(`✅ 已切换至 <b>${esc(m.title)}</b>（不删任何股票，所有仓位/盈亏预测已重算）`, "done", 3600, false);
}
function toggleHighWinMode() { cycleV17Mode(); }

function setQuickCapital(val) {
  const inp = document.getElementById("capitalInput");
  if (inp) inp.value = String(val);
  renderCapitalModalPreview();
}

function selectModalV17Mode(mk) {
  if (V17_MODES[mk]) {
    MODAL_SELECTED_MODE = mk;
    renderCapitalModalPreview();
  }
}

function renderCapitalModalPreview() {
  const inp = document.getElementById("capitalInput");
  const raw = parseFloat((inp && inp.value) || USER_CAPITAL);
  const cap = (!isNaN(raw) && raw >= 5000) ? raw : USER_CAPITAL;
  const wrap = document.getElementById("capModeCards");
  const consecL = getRecentConsecLossesJs();
  const cutChk = document.getElementById("chkStreakCut");
  const cutOn = cutChk ? cutChk.checked : STREAK_CUT_ON;
  const mult = (cutOn && consecL >= 3) ? 0.5 : 1.0;

  if (wrap) {
    wrap.innerHTML = V17_MODE_ORDER.map(mk => {
      const m = V17_MODES[mk];
      const sAmt = Math.round(cap * m.sWeight * mult);
      const aAmt = Math.round(cap * m.aWeight * mult);
      const annBt = Math.round(cap * (m.cagrPct / 100.0));
      const annReal = Math.round(annBt * 0.70);
      const ddRmb = Math.round(cap * (m.maxDdPct / 100.0));
      const active = MODAL_SELECTED_MODE === mk;
      return `<div class="cap-mode-card ${active ? 'active' : ''}" onclick="selectModalV17Mode('${mk}')">
        <div class="cap-mode-hd">
          <span>${active ? "🟢 " : "⚪ "}${esc(m.title)}</span>
          <span style="font-size:11px;color:#15803d;">胜率 ${m.winPct}%</span>
        </div>
        <div class="cap-mode-stats">
          • <b>单笔投入：</b>S级 <b>${fmtRmbShort(sAmt)}</b>${m.buyMode === "M8" ? ` (两枪各${fmtRmbShort(sAmt / 2)})` : ""} ｜ A级 <b>${fmtRmbShort(aAmt)}</b><br>
          • <b>年化推演：</b>2年回测约 <b style="color:#dc2626;">+${fmtRmbShort(annBt)}/年</b>（实盘打7折保守约 <b>+${fmtRmbShort(annReal)}/年</b>）<br>
          • <b>历史最大回撤坑：</b><b style="color:#16a34a;">-${fmtRmbShort(ddRmb)} (-${m.maxDdPct}%)</b> ｜ ${m.fourHalfOk ? "✅4/4半年度全正" : "⚡防踏空高盈利月"}
        </div>
      </div>`;
    }).join("");
  }
  const stEl = document.getElementById("capStreakStatus");
  if (stEl) {
    stEl.innerHTML = consecL >= 3
      ? `⚠️ 实盘账本当前已连续止损 <b>${consecL}</b> 笔：${cutOn ? "已自动触发半仓熔断（上方金额已减半）" : "未开启熔断，建议勾选！"}`
      : `✅ 实盘账本当前连亏 <b>${consecL}</b> 笔（正常满配仓位，连亏满3笔才会触发半仓保护）。`;
  }
}

function openCapitalModal() {
  MODAL_SELECTED_MODE = V17_MODE;
  const inp = document.getElementById("capitalInput");
  if (inp) inp.value = String(USER_CAPITAL);
  const chk = document.getElementById("chkStreakCut");
  if (chk) chk.checked = STREAK_CUT_ON;
  renderCapitalModalPreview();
  openModal("capitalModal");
}

function saveCapitalSettings() {
  const inp = document.getElementById("capitalInput");
  const val = parseFloat((inp && inp.value) || "");
  if (isNaN(val) || val < 5000) return alert("请输入不少于 5,000 元的有效可用本金");
  USER_CAPITAL = Math.round(val);
  V17_MODE = V17_MODES[MODAL_SELECTED_MODE] ? MODAL_SELECTED_MODE : "M7_S7";
  const chk = document.getElementById("chkStreakCut");
  STREAK_CUT_ON = chk ? Boolean(chk.checked) : true;
  try {
    localStorage.setItem(V17_CAP_KEY, String(USER_CAPITAL));
    localStorage.setItem(V17_MODE_KEY, V17_MODE);
    localStorage.setItem(V17_STREAK_CUT_KEY, STREAK_CUT_ON ? "1" : "0");
  } catch (_) {}
  closeModal("capitalModal");
  recomputeAndSortAll();
  updateHighWinModeBtn();
  renderTable();
  if (OPEN_CHART_CODE) updateOpenModalLiveDom();
  showGlobalRefresh(`✅ 已保存本金 <b>${fmtRmbShort(USER_CAPITAL)}</b> 与 <b>${esc(getV17ModeObj().shortBtn)}</b>，全池股数与盈亏预测已实时更新！`, "done", 4000, false);
}

let IND_FETCHING = false;
let ANN_FETCHING = false;
let SHOW_AUCTION_MANUAL = false;
const SMART_BATCH_KEY = "DWL_SMART_BATCH_V1";
function saveSmartBatchState(codes, title) {
  const arr = Array.from(new Set((codes || []).map(c => String(c).trim()).filter(Boolean)));
  try {
    if (arr.length) localStorage.setItem(SMART_BATCH_KEY, JSON.stringify({ codes: arr, title: title || "🩺 一键智选", ts: Date.now() }));
    else localStorage.removeItem(SMART_BATCH_KEY);
  } catch (_) {}
}
function loadSmartBatchState() {
  try {
    const obj = JSON.parse(localStorage.getItem(SMART_BATCH_KEY) || "null");
    if (obj && Array.isArray(obj.codes) && obj.codes.length) {
      return { codes: obj.codes.map(c => String(c).trim()).filter(Boolean), title: obj.title || "🩺 一键智选" };
    }
  } catch (_) {}
  return null;
}
let MODAL_NAV_CODES = [];
let MODAL_NAV_TITLE = "🩺 一键智选";
let INPUT_LOCK = false;
let LAST_TAB_TAP = { tab: "", ts: 0 };
const TAB_TITLE_MAP = {
  hold: "💼 持仓守护",
  t1_buy: "🎯 今日可买 T+1",
  t0_new: "📋 今日新选 T0",
  manual_smart: "🩺 诊股/自选",
  drawer: "📂 预备/过期待清",
  smart: "🩺 诊股/自选",
  manual: "🩺 诊股/自选",
};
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
    return { dateStr: `${y}-${mo}-${d}`, hmStr: `${String(h).padStart(2, "0")}:${String(mi).padStart(2, "0")}`, hm: h * 60 + mi };
  }
  const s = String(tsVal).trim().replace(/\//g, "-");
  const m = s.match(/^(\d{4}-\d{2}-\d{2})[ T](\d{2}):(\d{2})/);
  if (m) {
    const h = parseInt(m[2], 10), mi = parseInt(m[3], 10);
    return { dateStr: m[1], hmStr: `${m[2]}:${m[3]}`, hm: h * 60 + mi };
  }
  return null;
}
// 停盘全时段免过期：仅新交易日 9:25 正式开盘后才判昨日旧数据过期
function calcTradingMinsJs(tsVal) {
  const p = parseTsParts(tsVal);
  if (!p) return null;
  const nowP = getBjPartsNow();
  const refDate = getEffectiveTradeDate() || nowP.dateStr;
  const ctx = getLiveTimeContext();
  if (p.dateStr < refDate) return 9999;
  if (!ctx.isLive) {
    if (p.dateStr > refDate) return 0;
    return Math.max(0, 240 - hmToTradeMin(p.hm));
  }
  if (p.dateStr === refDate && p.hm < 9 * 60 + 25) return 9999;
  return Math.max(0, hmToTradeMin(nowP.hm) - hmToTradeMin(p.hm));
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
function getLiveShBull20() {
  const ma20 = Number(STATE.sh_ma20 || 0);
  if (ma20 > 0) {
    const curSh = LIVE_MKT.shClose != null ? LIVE_MKT.shClose : Number(STATE.sh_close || 0);
    if (curSh > 0) return { bull20: curSh >= ma20, ma20, sh: curSh };
  }
  return { bull20: STATE.sh_bull20 !== false, ma20, sh: Number(STATE.sh_close || 0) };
}
function sanitizePat(raw) {
  const s = String(raw || "").trim();
  const m = s.match(/(?:ghp|github_pat)_[A-Za-z0-9_]+/);
  return m ? m[0] : s.replace(/[^\x21-\x7E]/g, "");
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
  if (st === 422) return "工作流输入参数不匹配，已尝试自动降级兼容";
  if (/Failed to fetch|NetworkError|Load failed/i.test(msg)) return "手机当前网络连不上 api.github.com（请检查网络/加速节点后重试）";
  return msg;
}
let GLOBAL_BAR_TIMER = null;
function showGlobalRefresh(msg, mode="busy", autoHideMs=0, showReload=false) {
  const bar = document.getElementById("globalRefreshBar");
  const txt = document.getElementById("globalRefreshMsg");
  const rBtn = document.getElementById("grbReloadBtn");
  if (!bar || !txt) return;
  if (GLOBAL_BAR_TIMER) { clearTimeout(GLOBAL_BAR_TIMER); GLOBAL_BAR_TIMER = null; }
  txt.innerHTML = msg;
  bar.className = `global-refresh-bar show ${mode}`;
  if (rBtn) rBtn.style.display = showReload ? "inline-block" : "none";
  if (autoHideMs > 0) {
    GLOBAL_BAR_TIMER = setTimeout(() => { bar.className = "global-refresh-bar"; }, autoHideMs);
  }
}
function hideGlobalRefresh() {
  const bar = document.getElementById("globalRefreshBar");
  if (bar) bar.className = "global-refresh-bar";
}
function showStatus(msg, level) {
  if (INPUT_LOCK) return;
  const el = document.getElementById("statusBar");
  el.innerHTML = msg;
  const cls = level === true || level === "err" ? " err" : (level === "warn" ? " warn" : "");
  el.className = "status-bar show" + cls;
}
function openModal(id) {
  INPUT_LOCK = true;
  document.body.style.overflow = "hidden";
  const el = document.getElementById(id);
  if (el) el.classList.add("show");
}
function closeModal(id) {
  const el = document.getElementById(id);
  if (el) el.classList.remove("show");
  if (!isAnyInputModalOpen()) {
    INPUT_LOCK = false;
    document.body.style.overflow = "";
    if (PENDING_TABLE_RENDER) {
      PENDING_TABLE_RENDER = false;
      renderTable();
      updateOpenModalLiveDom();
    }
  }
}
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
  updateHighWinModeBtn();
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
  if (!clean) { box.style.color = "#b91c1c"; box.innerHTML = "❌ 请先在上方粘贴 ghp_ 开头的钥匙再测试。"; return; }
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
// ==================== 老王行情中枢（停盘免清空） ====================
function isHubObjFresh(obj, td) {
  if (!obj || typeof obj !== "object") return false;
  if (td && obj.d && obj.d < td) return false;
  const ctx = getLiveTimeContext();
  if (ctx.isLive && obj.ts) {
    const age = calcTradingMinsJs(obj.ts);
    if (age !== null && age >= 9999) return false;
  }
  return true;
}
function getHubCache() {
  const td = getEffectiveTradeDate() || getBjPartsNow().dateStr;
  try {
    const obj = JSON.parse(localStorage.getItem(HUB_CACHE_KEY) || "null");
    if (!isHubObjFresh(obj, td)) { localStorage.removeItem(HUB_CACHE_KEY); return null; }
    return obj;
  } catch (_) { return null; }
}
function saveHubCache(hub) {
  if (!hub || typeof hub !== "object") return;
  try { localStorage.setItem(HUB_CACHE_KEY, JSON.stringify(hub)); } catch (_) {}
}
function getActiveHub() {
  const td = getEffectiveTradeDate() || getBjPartsNow().dateStr;
  const stHub = isHubObjFresh(STATE.lw_hub, td) ? STATE.lw_hub : null;
  const locHub = getHubCache();
  if (stHub && locHub) return (String(locHub.ts || "") >= String(stHub.ts || "")) ? locHub : stHub;
  return locHub || stHub || null;
}
function getIndCache() {
  try { const obj = JSON.parse(localStorage.getItem(IND_CACHE_KEY) || "{}"); return (obj && typeof obj === "object") ? obj : {}; } catch (_) { return {}; }
}
function saveIndCache(mp) { try { localStorage.setItem(IND_CACHE_KEY, JSON.stringify(mp || {})); } catch (_) {} }

function getLocalCalcCache() {
  try {
    const obj = JSON.parse(localStorage.getItem(LOCAL_CALC_CACHE_KEY) || "{}");
    return (obj && typeof obj === "object") ? obj : {};
  } catch (_) { return {}; }
}
function saveLocalCalcCache(mp) {
  try {
    const keys = Object.keys(mp || {});
    if (keys.length > 80) {
      keys.sort((a, b) => Number((mp[a] && mp[a]._saved_ms) || 0) - Number((mp[b] && mp[b]._saved_ms) || 0));
      keys.slice(0, keys.length - 80).forEach(k => delete mp[k]);
    }
    localStorage.setItem(LOCAL_CALC_CACHE_KEY, JSON.stringify(mp || {}));
  } catch (_) {}
}
function saveLocalCalcEntry(code, s) {
  const cStr = String(code || "").trim();
  if (!cStr || !s) return;
  const mp = getLocalCalcCache();
  mp[cStr] = {
    tech_date: s.tech_date || "",
    tech_ts: s.tech_ts || "",
    tech_close: s.tech_close,
    lights: s.lights,
    scr: s.scr,
    winner: s.winner,
    bot_support: s.bot_support,
    box_amp20: s.box_amp20,
    gain60: s.gain60,
    pos_250: s.pos_250,
    c1_cmd: s.c1_cmd,
    c2_top: s.c2_top, c2_bot: s.c2_bot,
    c3_top: s.c3_top, c3_bot: s.c3_bot,
    c4_top: s.c4_top, c4_bot: s.c4_bot,
    hit_summary: s.hit_summary,
    v98_tag: s.v98_tag,
    zones: s.zones,
    health_score: s.health_score,
    focus_score: s.focus_score,
    bad_red_tags: s.bad_red_tags,
    bad_red_reasons: s.bad_red_reasons,
    has_fatal_risk: Boolean(s.has_fatal_risk),
    need_calc: false,
    _saved_ms: Date.now(),
  };
  saveLocalCalcCache(mp);
}
let LOCAL_CALC_PERSIST_TIMER = null;
function schedulePersistLocalCalc() {
  if (!getPat() || !REPO) return;
  if (LOCAL_CALC_PERSIST_TIMER) clearTimeout(LOCAL_CALC_PERSIST_TIMER);
  LOCAL_CALC_PERSIST_TIMER = setTimeout(() => {
    LOCAL_CALC_PERSIST_TIMER = null;
    persistStateToGitHub().catch(err => console.log("本地秒算结果同步云端跳过:", err && err.message));
  }, 1600);
}
const AUTO_HEAL_TRIED = new Set();
async function autoHealPendingLocalCalc() {
  const pending = (STATE.rows || [])
    .filter(r => isStockPendingCalc(r) && !AUTO_HEAL_TRIED.has(String(r.code || "").trim()))
    .map(r => String(r.code || "").trim())
    .filter(Boolean);
  if (!pending.length) return;
  pending.forEach(c => AUTO_HEAL_TRIED.add(c));
  const okCnt = await runLocalFourChartsBatch(pending.slice(0, 20), false);
  if (okCnt > 0) schedulePersistLocalCalc();
}

function getAnnCache() {
  try { const obj = JSON.parse(localStorage.getItem(ANN_CACHE_KEY) || "{}"); return (obj && typeof obj === "object") ? obj : {}; } catch (_) { return {}; }
}
function saveAnnCache(mp) { try { localStorage.setItem(ANN_CACHE_KEY, JSON.stringify(mp || {})); } catch (_) {} }
const PROF_TTL_MS = 14 * 86400 * 1000;
function getProfCache() {
  try { const obj = JSON.parse(localStorage.getItem(PROF_CACHE_KEY) || "{}"); return (obj && typeof obj === "object") ? obj : {}; } catch (_) { return {}; }
}
function saveProfCache(mp) { try { localStorage.setItem(PROF_CACHE_KEY, JSON.stringify(mp || {})); } catch (_) {} }
function jsonpRequest(url, cbParamName="callback", timeoutMs=4500) {
  return new Promise(resolve => {
    const cb = `_dwlJp_${Date.now()}_${Math.floor(Math.random() * 1000000)}`;
    const sc = document.createElement("script");
    let done = false;
    const finish = (val) => {
      if (done) return; done = true; clearTimeout(timer);
      try { delete window[cb]; } catch (_) { window[cb] = undefined; }
      try { sc.remove(); } catch (_) {}
      resolve(val);
    };
    const timer = setTimeout(() => finish(null), timeoutMs);
    window[cb] = (res) => finish(res);
    sc.onerror = () => finish(null);
    const sep = url.includes("?") ? "&" : "?";
    sc.src = `${url}${sep}${cbParamName}=${cb}&_=${Date.now()}`;
    document.head.appendChild(sc);
  });
}
function getEmSecuCode(code) {
  const c = String(code || "").trim();
  return `${c}.${(c.startsWith("6") || c.startsWith("9")) ? "SH" : "SZ"}`;
}
async function fetchStockProfileLive(code, force=false) {
  const cStr = String(code || "").trim();
  if (!cStr) return null;
  const s = (STATE.rows || []).find(x => String(x.code).trim() === cStr);
  if (!force && s && s.profile && (s.profile.brief || (Array.isArray(s.profile.concepts) && s.profile.concepts.length))) {
    return s.profile;
  }
  const cache = getProfCache();
  const hit = cache[cStr];
  if (!force && hit && hit.val && (Date.now() - Number(hit.ts || 0)) < PROF_TTL_MS && (hit.val.brief || (hit.val.concepts && hit.val.concepts.length))) {
    if (s) s.profile = hit.val;
    return hit.val;
  }
  const secu = getEmSecuCode(cStr);
  const fEnc = encodeURIComponent(`(SECUCODE="${secu}")`);
  const [resBoard, resBasic, resCore] = await Promise.all([
    jsonpRequest(`https://datacenter-web.eastmoney.com/api/data/v1/get?reportName=RPT_F10_CORETHEME_BOARDTYPE&columns=BOARD_NAME,IS_PRECISE,BOARD_RANK&filter=${fEnc}&pageSize=30&sortColumns=BOARD_RANK&sortTypes=1`),
    jsonpRequest(`https://datacenter-web.eastmoney.com/api/data/v1/get?reportName=RPT_F10_ORG_BASICINFO&columns=ORG_NAME,EM2016,PROVINCE,MAIN_BUSINESS,ORG_PROFILE&filter=${fEnc}&pageSize=1`),
    jsonpRequest(`https://datacenter-web.eastmoney.com/api/data/v1/get?reportName=RPT_F10_CORETHEME_CONTENT&columns=KEY_CLASSIF,KEYWORD,MAINPOINT_CONTENT,MAINPOINT_NUM&filter=${fEnc}&pageSize=8&sortColumns=MAINPOINT_NUM&sortTypes=1`),
  ]);
  const concepts = [];
  const bRows = (resBoard && resBoard.result && Array.isArray(resBoard.result.data)) ? resBoard.result.data : [];
  bRows.forEach(x => {
    const bn = String((x && x.BOARD_NAME) || "").trim();
    if (bn && !concepts.includes(bn) && !/板块$|昨日|融资融券|深股通|沪股通|标准普尔|富时罗素|MSCI|转融券|机构重仓|百元股|中证500|沪深300/.test(bn)) {
      concepts.push(bn);
    }
  });
  const basic = (resBasic && resBasic.result && Array.isArray(resBasic.result.data) && resBasic.result.data[0]) ? resBasic.result.data[0] : {};
  const indStr = String((s && s.real_industry) || basic.EM2016 || "").split("-").pop().trim();
  const mainBiz = String(basic.MAIN_BUSINESS || "").trim();
  const briefFull = String(basic.ORG_PROFILE || "").trim();
  const cRows = (resCore && resCore.result && Array.isArray(resCore.result.data)) ? resCore.result.data : [];
  const highlights = cRows.map(x => ({
    t: String((x && (x.KEYWORD || x.KEY_CLASSIF)) || "核心题材").trim(),
    c: String((x && x.MAINPOINT_CONTENT) || "").trim()
  })).filter(x => x.c).slice(0, 6);
  const prof = {
    ind: indStr || (s && s.real_industry) || "主板",
    org_name: String(basic.ORG_NAME || "").trim(),
    province: String(basic.PROVINCE || "").trim(),
    concepts: concepts.slice(0, 18),
    main_biz: mainBiz,
    brief: briefFull,
    highlights,
  };
  if (prof.brief || prof.main_biz || prof.concepts.length || prof.highlights.length) {
    cache[cStr] = { val: prof, ts: Date.now() };
    saveProfCache(cache);
    if (s) s.profile = prof;
  }
  return prof;
}

function buildIntradayTimeSlots() {
  const slots = [];
  const pad = n => String(n).padStart(2, "0");
  for (let m = 9 * 60 + 30; m <= 11 * 60 + 30; m++) slots.push(`${pad(Math.floor(m / 60))}:${pad(m % 60)}`);
  for (let m = 13 * 60 + 1; m <= 15 * 60; m++) slots.push(`${pad(Math.floor(m / 60))}:${pad(m % 60)}`);
  return slots;
}
const INTRADAY_SLOTS = buildIntradayTimeSlots();

async function fetchIntradayMinuteData(code, force=false) {
  const cStr = String(code || "").trim();
  if (!cStr) return null;
  const cached = INTRADAY_DATA_CACHE[cStr];
  if (!force && cached && (Date.now() - cached.ts) < 12000) return cached.data;
  const secid = `${(cStr.startsWith("6") || cStr.startsWith("9")) ? "1" : "0"}.${cStr}`;
  // 1) 东财分时 JSONP（自带昨收 preClose 和逐分钟均价 avgPrice）
  const emRes = await jsonpRequest(`https://push2.eastmoney.com/api/qt/stock/trends2/get?fields1=f1,f2,f3,f4,f5,f6,f7,f8,f9,f10,f11,f12,f13&fields2=f51,f52,f53,f54,f55,f56,f57,f58&secid=${secid}&ndays=1&iscr=0`, "cb", 4200);
  if (emRes && emRes.data && Array.isArray(emRes.data.trends) && emRes.data.trends.length) {
    const preClose = Number(emRes.data.preClose || 0);
    const byTime = {};
    let dateStr = "";
    emRes.data.trends.forEach(line => {
      const parts = String(line || "").split(",");
      if (parts.length >= 8) {
        const dt = parts[0].trim();
        dateStr = dt.slice(0, 10);
        const hm = dt.slice(11, 16);
        const px = parseFloat(parts[2]), avg = parseFloat(parts[7]), vol = parseFloat(parts[5]);
        if (!isNaN(px) && px > 0) byTime[hm] = { px, avg: (!isNaN(avg) && avg > 0) ? avg : px, vol: isNaN(vol) ? 0 : vol };
      }
    });
    const prices = [], avgs = [], vols = [];
    let lastPx = null, lastAvg = null, lastTime = "";
    INTRADAY_SLOTS.forEach(hm => {
      if (byTime[hm]) {
        prices.push(byTime[hm].px); avgs.push(byTime[hm].avg); vols.push(byTime[hm].vol);
        lastPx = byTime[hm].px; lastAvg = byTime[hm].avg; lastTime = hm;
      } else {
        prices.push(null); avgs.push(null); vols.push(null);
      }
    });
    if (preClose > 0 && lastPx !== null) {
      const out = { code: cStr, date: dateStr, preClose, times: INTRADAY_SLOTS, prices, avgs, vols, lastPx, lastAvg, lastTime };
      INTRADAY_DATA_CACHE[cStr] = { ts: Date.now(), data: out };
      return out;
    }
  }
  // 2) 兜底：腾讯分时 JS 接口（零 CORS）
  const sym = getPrefix(cStr) + cStr;
  const qqData = await new Promise(resolve => {
    const vName = `_dwlMin_${sym}_${Math.floor(Math.random() * 100000)}`;
    const sc = document.createElement("script");
    let done = false;
    const finish = (val) => {
      if (done) return; done = true; clearTimeout(timer);
      try { delete window[vName]; } catch (_) { window[vName] = undefined; }
      try { sc.remove(); } catch (_) {}
      resolve(val);
    };
    const timer = setTimeout(() => finish(null), 4200);
    sc.onload = () => {
      try {
        const obj = window[vName];
        const node = obj && obj.data && obj.data[sym];
        const arr = node && node.data && Array.isArray(node.data.data) ? node.data.data : [];
        const qtArr = node && node.qt && Array.isArray(node.qt[sym]) ? node.qt[sym] : [];
        const preClose = parseFloat(qtArr[4] || 0);
        if (arr.length && preClose > 0) {
          const byTime = {};
          let prevCumVol = 0, prevCumAmt = 0;
          arr.forEach(line => {
            const p = String(line || "").trim().split(/\s+/);
            if (p.length >= 4) {
              const hm = `${p[0].slice(0, 2)}:${p[0].slice(2, 4)}`;
              const px = parseFloat(p[1]), cVol = parseFloat(p[2]), cAmt = parseFloat(p[3]);
              const avg = (cVol > 0 && cAmt > 0) ? (cAmt / (cVol * 100.0)) : px;
              const mv = Math.max(0, cVol - prevCumVol);
              prevCumVol = cVol; prevCumAmt = cAmt;
              if (!isNaN(px) && px > 0) byTime[hm] = { px, avg: (avg > preClose * 0.8 && avg < preClose * 1.2) ? Math.round(avg * 100) / 100 : px, vol: mv };
            }
          });
          const prices = [], avgs = [], vols = [];
          let lastPx = null, lastAvg = null, lastTime = "";
          INTRADAY_SLOTS.forEach(hm => {
            if (byTime[hm]) {
              prices.push(byTime[hm].px); avgs.push(byTime[hm].avg); vols.push(byTime[hm].vol);
              lastPx = byTime[hm].px; lastAvg = byTime[hm].avg; lastTime = hm;
            } else {
              prices.push(null); avgs.push(null); vols.push(null);
            }
          });
          const rawD = String((node.data && node.data.date) || "");
          const dateStr = rawD.length === 8 ? `${rawD.slice(0, 4)}-${rawD.slice(4, 6)}-${rawD.slice(6, 8)}` : "";
          if (lastPx !== null) return finish({ code: cStr, date: dateStr, preClose, times: INTRADAY_SLOTS, prices, avgs, vols, lastPx, lastAvg, lastTime });
        }
      } catch (_) {}
      finish(null);
    };
    sc.onerror = () => finish(null);
    sc.src = `https://web.ifzq.gtimg.cn/appstock/app/minute/query?_var=${vName}&code=${sym}&_=${Date.now()}`;
    document.head.appendChild(sc);
  });
  if (qqData) INTRADAY_DATA_CACHE[cStr] = { ts: Date.now(), data: qqData };
  return qqData;
}

function isValidIndustryName(ind) {
  const s = String(ind || "").trim();
  if (!s || s.length < 2) return false;
  return !/^(主板|沪深主板|深市主板|沪市主板|待识别|未知|精准宽基|其他|-|--)$/.test(s);
}
function isTailBuyEligibleJs(r) {
  if (!r) return false;
  const pt = normalizePoolTypeJs(r.pool_type);
  const hw = String(r.hit_word || "").trim();
  return pt === "LOW_QI" || pt === "DI_TO_QI" || hw === "推" || hw === "低灯启" || hw === "底→启";
}
function calcContinuousHealthScoreJs(r) {
  if (!r) return 0;
  const lights = Number(r.lights || 0);
  const scr = r.scr != null ? Number(r.scr) : null;
  const bs = r.bot_support != null ? Number(r.bot_support) : null;
  const winner = r.winner != null ? Number(r.winner) : null;
  const alphaId = r.alpha_id != null ? Number(r.alpha_id) : 0;
  const vwapHold = (r.vwap_hold !== false);
  const px = Number(r.price || 0);
  const ma = getStockMaContext(r.code);
  let sc = 0;
  sc += Math.min(Math.max(lights, 0), 6) * 3.0;
  if (ma.bbi && px > 0) {
    if (px >= ma.bbi * 0.998) sc += 10;
    else if (px >= ma.bbi * 0.975) sc += 5;
  } else if (lights >= 4) {
    sc += 6;
  }
  if (scr != null) {
    if (scr <= 12.0) sc += 11;
    else if (scr <= 15.0) sc += 8;
    else if (scr <= 20.0) sc += 4;
  } else sc += 4;
  if (bs != null) {
    if (bs >= 30) sc += 8;
    else if (bs >= 15) sc += 5;
    else if (bs >= 8) sc += 2;
  }
  if (vwapHold) sc += 4;
  if (alphaId > 0) sc += Math.min(alphaId * 1.2, 5);
  if (winner != null && winner >= 35 && winner <= 88) sc += 4;
  if (r.is_loss) sc -= 6;
  sc = Math.round(Math.max(5, Math.min(62, sc)));
  if (r.has_fatal_risk) sc = Math.min(sc, 22);
  return sc;
}
function getEffectiveTechBaseJs(r) {
  const rawFocus = Number(r.focus_score || 0);
  const healthSc = Number(r.health_score || 0) || calcContinuousHealthScoreJs(r);
  r.health_score = healthSc;
  if (normalizePoolTypeJs(r.pool_type) === "COIL_PREP") return rawFocus;
  if (isStockPendingCalc(r)) return 0;
  if (r.has_fatal_risk) return Math.min(rawFocus || healthSc, 25);
  return Math.max(rawFocus, healthSc);
}
function getT1FrozenScoreJs(r) {
  if (!r) return 0;
  const sigRk = Number(r.signal_rank_score || 0);
  if (sigRk >= 50) return Math.round(sigRk);
  const sigSc = Number(r.signal_score || r.focus_score || 0);
  const mpW = parseToWan(r.signal_lw_mp ?? r.lw_mingpan);
  const apW = parseToWan(r.signal_lw_ap ?? r.lw_anpan);
  if (!isNaN(mpW) || !isNaN(apW)) {
    const tmp = Object.assign({}, r, { focus_score: Math.max(sigSc, 54), lw_mingpan: r.signal_lw_mp ?? r.lw_mingpan, lw_anpan: r.signal_lw_ap ?? r.lw_anpan });
    return Math.max(Number(r.rank_score || 0), calcFinalRankScoreJs(tmp, r._hub));
  }
  return Math.max(sigSc, Number(r.rank_score || 0));
}
function isVerifiedLwPassJs(r, useSignalLw=false) {
  const mpRaw = useSignalLw ? (r.signal_lw_mp ?? r.lw_mingpan) : r.lw_mingpan;
  const apRaw = useSignalLw ? (r.signal_lw_ap ?? r.lw_anpan) : r.lw_anpan;
  const mpW = parseToWan(mpRaw), apW = parseToWan(apRaw);
  if (isNaN(mpW) && isNaN(apW)) return false;
  const m = isNaN(mpW) ? 0 : mpW, a = isNaN(apW) ? 0 : apW;
  return a > 0 && ((m > 0) || (m + a >= 0) || (a >= Math.abs(m) * 0.55));
}
function toggleMarketDetails() {
  const el = document.getElementById("marketDetailsWrap");
  if (el) el.style.display = (el.style.display === "none") ? "block" : "none";
}
function toggleHomeTools() {
  const el = document.getElementById("homeToolsWrap");
  if (el) el.style.display = (el.style.display === "none") ? "block" : "none";
}
function setDrawerSub(sub) {
  DRAWER_SUB = sub;
  renderTable();
}
function cleanSecName(s) { return String(s || "").replace(/[ⅠⅡ\s]/g, "").replace(/行业$/g, "").trim(); }
function matchSectorName(indName, secName) {
  const a = cleanSecName(indName), b = cleanSecName(secName);
  if (!a || !b || a.length < 2 || b.length < 2) return false;
  if (a === b || a.includes(b) || b.includes(a)) return true;
  for (let i = 0; i < SECTOR_ALIAS_GROUPS.length; i++) {
    const g = SECTOR_ALIAS_GROUPS[i];
    const ha = g.some(k => { const ck = cleanSecName(k); return a === ck || a.includes(ck) || ck.includes(a); });
    const hb = g.some(k => { const ck = cleanSecName(k); return b === ck || b.includes(ck) || ck.includes(b); });
    if (ha && hb) return true;
  }
  return false;
}
function evaluateHubMacroState(hub) {
  if (!hub) return { ready: false, level: "none", title: "", retreat: false, caution: false, highBomb: false, lowHeight: false, nukeStocks: [], overhotStocks: [] };
  const m = hub.m || {};
  const z = hub.z || null;
  const hot = Array.isArray(hub.hot) ? hub.hot : [];
  const nukeStocks = hot.slice(0, 10).filter(x => x && x.p != null && Number(x.p) <= -8.5);
  const overhotStocks = hot.slice(0, 15).filter(x => x && x.nf != null && Number(x.nf) >= 70.0 && (x.p == null || Number(x.p) >= 5.0));
  const trueBombRate = (z && (Number(z.zt) + Number(z.zb)) > 0) ? Math.round(Number(z.zb) / (Number(z.zt) + Number(z.zb)) * 1000) / 10 : (z && z.rate != null ? Number(z.rate) : null);
  const highBomb = Boolean(z && ((trueBombRate != null && trueBombRate >= 38.0) || (z.r1 != null && Number(z.r1) < 50.0)));
  const lowHeight = Boolean(z && z.max != null && Number(z.max) <= 3);
  const shrinkHeavy = (m.amtd != null && Number(m.amtd) <= -2500);
  const mfHeavyOut = (m.mf != null && Number(m.mf) <= -400);
  const shrinkMid = (m.amtd != null && Number(m.amtd) <= -1500);
  const mfMidOut = (m.mf != null && Number(m.mf) <= -300);
  const medWeak = (m.med != null && Number(m.med) <= -0.8);
  const highNuke = nukeStocks.some(x => Number(x.rk || 99) <= 5);
  const retreat = (shrinkHeavy && mfHeavyOut) || highNuke || (m.mf != null && Number(m.mf) <= -700);
  const caution = !retreat && (shrinkMid || mfMidOut || medWeak || nukeStocks.length >= 2 || highBomb);
  const warm = !retreat && !caution && ((m.mf != null && Number(m.mf) >= 0) || (m.amtd != null && Number(m.amtd) >= 1000) || (m.med != null && Number(m.med) >= 0.3));
  let level = "neutral", title = "📡 老王行情中枢已联动";
  if (retreat) {
    level = "retreat";
    title = highNuke
      ? `⛈️ 高标核按退潮警报（热榜${nukeStocks[0].n} ${Number(nukeStocks[0].p).toFixed(1)}% · 严禁追高/压仓一档）`
      : `⛈️ 缩量主力抽血警报（成交同比${m.amtd ?? "-"}亿 · 主力${m.mf ?? "-"}亿 · 管住手压仓）`;
  } else if (highBomb) {
    level = "diverge";
    title = `🧨 高炸板绞肉警报（炸板率${z.rate ?? "-"}%${z.r1 != null ? "/首板封" + z.r1 + "%" : ""} · 严禁追高打杂毛板）`;
  } else if (caution) {
    level = "diverge";
    title = `🌀 中枢缩量分化提醒（中位${m.med != null ? m.med + "%" : "-"} · 主力${m.mf ?? "-"}亿 · 防电风扇轮动）`;
  } else if (warm) {
    level = "warm";
    title = `☀️ 老王中枢偏暖（主力${m.mf ?? "-"}亿 · 成交同比${m.amtd != null && m.amtd > 0 ? "+" : ""}${m.amtd ?? "-"}亿 · 顺主线低吸）`;
  }
  return { ready: true, level, title, retreat, caution, highBomb, lowHeight, nukeStocks, overhotStocks };
}
function evaluateHubFactor(r, hub) {
  const empty = { delta: 0, secStatus: "none", secName: "", secFlow: null, secZt: 0, secDivAbsorb: false, hotStatus: "none", hotItem: null, usStatus: "none", badges: [], desc: "" };
  const code = String(r.code || "").trim();
  const ind = String(r.real_industry || "").trim();
  let delta = 0;
  let secStatus = "none", secName = "", secFlow = null, secZt = 0, secDivAbsorb = false;
  let hotStatus = "none", hotItem = null;
  const badges = [];
  const notes = [];
  if (hub) {
    const topList = Array.isArray(hub.top) ? hub.top : [];
    const botList = Array.isArray(hub.bot) ? hub.bot : [];
    const hotList = Array.isArray(hub.hot) ? hub.hot : [];
    const usList = Array.isArray(hub.us) ? hub.us : [];
    if (ind) {
      const hitTop = topList.find(s => matchSectorName(ind, s.n));
      const hitBot = !hitTop ? botList.find(s => matchSectorName(ind, s.n)) : null;
      if (hitTop) {
        secStatus = "top"; secName = hitTop.n; secFlow = hitTop.f; secZt = Number(hitTop.zt || 0);
        secDivAbsorb = (hitTop.p != null && Number(hitTop.p) < 0 && Number(hitTop.f) >= 8.0);
        delta += 5;
        badges.push({ cls: "wind", txt: secDivAbsorb ? "🔥分歧吸筹+5" : "🔥主线+5" });
        notes.push(`命中主线流入前8【${hitTop.n} +${hitTop.f}亿${secZt > 0 ? "/" + secZt + "板" : ""}】`);
      } else if (hitBot) {
        secStatus = "bot"; secName = hitBot.n; secFlow = hitBot.f;
        delta -= 8;
        badges.push({ cls: "bleed", txt: "⚠️失血-8" });
        notes.push(`撞上失血倒数前5【${hitBot.n} ${hitBot.f}亿】，防板块拖累`);
      }
      for (let i = 0; i < usList.length; i++) {
        const u = usList[i];
        const mapList = US_SECTOR_MAP[u.n] || [];
        if (mapList.some(k => matchSectorName(ind, k))) {
          const up = Number(u.p || 0);
          if (up >= 2.0) {
            badges.push({ cls: "us-up", txt: `🇺🇸${u.n}+${up.toFixed(1)}%防高开` });
            notes.push(`美股${u.n}大涨+${up.toFixed(1)}%：持仓趁早盘冲高兑现，空仓防高开低走严禁追高`);
          } else if (up <= -2.0) {
            delta -= 5;
            badges.push({ cls: "us-dn", txt: `🇺🇸外盘拖累-5` });
            notes.push(`美股${u.n}大跌${up.toFixed(1)}%：次日低开风险大，严防接飞刀`);
          }
          break;
        }
      }
    }
    const hitHot = hotList.find(x => String(x.c || "").trim() === code);
    if (hitHot) {
      hotItem = hitHot;
      const pct = hitHot.p != null ? Number(hitHot.p) : Number(r.change_pct || 0);
      const nf = hitHot.nf != null ? Number(hitHot.nf) : null;
      const g60 = Number(r.gain60 || 0), p250 = Number(r.pos_250 || 50);
      const isHigh = g60 >= 30 || p250 >= 65 || pct >= 7.0;
      if (pct <= -5.0) {
        hotStatus = "nuke"; delta -= 10;
        badges.push({ cls: "hot-nuke", txt: "💀热榜核按" });
        notes.push(`东财热榜第${hitHot.rk}名大跌(${pct.toFixed(1)}%)，高标核按严防踩踏`);
      } else if (nf !== null && nf >= 70.0 && isHigh) {
        hotStatus = "overhot"; delta -= 5;
        badges.push({ cls: "hot-over", txt: `🧨新粉${nf.toFixed(0)}%-5` });
        notes.push(`热榜第${hitHot.rk}名但新粉占比达${nf.toFixed(1)}%，防接盘闷杀`);
      } else if (g60 < 38 && (nf === null || nf < 70.0)) {
        hotStatus = "boost"; delta += 3;
        badges.push({ cls: "hot-up", txt: `📣热榜#${hitHot.rk}+3` });
        notes.push(`低位进东财热榜第${hitHot.rk}名，利次日溢价`);
      } else {
        hotStatus = "watch";
        badges.push({ cls: "hot-up", txt: `📣热榜#${hitHot.rk}` });
        notes.push(`东财热榜第${hitHot.rk}名`);
      }
    }
  }
  // 公告雷 (-12禁精选) 与 正面催化 (+5)
  if (r._annMine && r._annMine.hit) {
    delta -= 12;
    badges.push({ cls: "ann-mine", txt: "💣公告雷" });
    notes.push(`近15天公告命中【${r._annMine.kw}】：${r._annMine.title}`);
  } else if (r._annMine && r._annMine.pos) {
    delta += 5;
    badges.push({ cls: "ann-pos", txt: `🌟${r._annMine.kw}+5` });
    notes.push(`近15天正面催化【${r._annMine.kw}】：${r._annMine.title}`);
  }
  return { delta, secStatus, secName, secFlow, secZt, secDivAbsorb, hotStatus, hotItem, badges, desc: notes.join("；") };
}
function renderHubBar() {
  const el = document.getElementById("hubBar");
  if (!el) return;
  const hub = getActiveHub();
  if (!hub || !(hub.m || hub.z || (hub.us && hub.us.length) || (hub.top && hub.top.length) || (hub.bot && hub.bot.length) || (hub.hot && hub.hot.length))) {
    el.className = "hub-bar show";
    el.innerHTML = `<div class="hub-empty-tip"><span>📡 <b>老王行情中枢未同步</b>（接入后启用：宏观总闸 + 涨停炸板情绪 + 美股强映射 + 主线+5/失血-8 + 热榜避雷）</span><button class="btn-mini btn-teal" onclick="openLaowangHubPage()">去老王行情页一键捕获 ↗</button></div>`;
    return;
  }
  const st = evaluateHubMacroState(hub);
  const m = hub.m || {};
  const z = hub.z || null;
  const tp = parseTsParts(hub.ts);
  const tsTxt = tp ? `${tp.dateStr.slice(5)} ${tp.hmStr}` : (hub.d || "今日");
  el.className = `hub-bar show ${st.level}`;
  const chips = [];
  if (m.up != null && m.dn != null) {
    const medTxt = m.med != null ? ` · 中位 <b class="${m.med >= 0 ? 'red' : 'grn'}">${m.med >= 0 ? '+' : ''}${m.med}%</b>` : "";
    chips.push(`<span class="hm-chip">涨跌 <b class="red">${m.up}</b>:${m.flat ?? "-"}:<b class="grn">${m.dn}</b>${medTxt}</span>`);
  }
  if (m.mf != null) {
    const mfdTxt = m.mfd != null ? ` (同比${m.mfd >= 0 ? '+' : ''}${m.mfd}亿)` : "";
    chips.push(`<span class="hm-chip">主力净流 <b class="${m.mf >= 0 ? 'red' : 'grn'}">${m.mf >= 0 ? '+' : ''}${m.mf}亿</b>${mfdTxt}</span>`);
  }
  if (m.amt != null) {
    const amtdTxt = m.amtd != null ? ` (同比<b class="${m.amtd >= 0 ? 'red' : 'grn'}">${m.amtd >= 0 ? '+' : ''}${m.amtd}亿</b>)` : "";
    chips.push(`<span class="hm-chip">两市成交 <b class="ylw">${m.amt}亿</b>${amtdTxt}</span>`);
  }
  if (z) {
    const dispRate = (Number(z.zt) + Number(z.zb)) > 0 ? Math.round(Number(z.zb) / (Number(z.zt) + Number(z.zb)) * 1000) / 10 : z.rate;
    const rateCls = (dispRate != null && dispRate >= 38) ? "grn" : "red";
    const r1Txt = z.r1 != null ? ` · 首板封<b class="${z.r1 < 50 ? 'grn' : 'red'}">${z.r1}%</b>` : "";
    chips.push(`<span class="hm-chip">🔥涨停情绪 封<b class="red">${z.zt ?? "-"}</b>/炸${z.zb ?? "-"} · 炸板率<b class="${rateCls}">${dispRate ?? "-"}%</b> · 最高<b class="ylw">${z.max ?? "-"}板</b>${r1Txt}</span>`);
  }
  const topHtml = (hub.top && hub.top.length)
    ? `<div class="hub-sec-row"><span class="hub-lbl">🔥 主线流入前${hub.top.length}(+5分)：</span>${hub.top.map(s => `<span class="sec-tag in">${esc(s.n)} +${s.f}亿${s.zt > 0 ? "·" + s.zt + "板" : ""}${(s.p != null && s.p < 0 && s.f >= 8) ? "[吸]" : ""}</span>`).join("")}</div>`
    : "";
  const botHtml = (hub.bot && hub.bot.length)
    ? `<div class="hub-sec-row"><span class="hub-lbl">⚠️ 失血倒数前${hub.bot.length}(-8分)：</span>${hub.bot.map(s => `<span class="sec-tag out">${esc(s.n)} ${s.f}亿</span>`).join("")}</div>`
    : "";
  const usHtml = (hub.us && hub.us.length)
    ? `<div class="hub-sec-row"><span class="hub-lbl">🇺🇸 美股强映射(涨防高开/跌避雷)：</span>${hub.us.map(u => `<span class="sec-tag ${Number(u.p) >= 0 ? 'us-up' : 'us-dn'}">${esc(u.n)} ${Number(u.p) >= 0 ? '+' : ''}${u.p}%</span>`).join("")}</div>`
    : "";
  let hotRowHtml = "";
  if (hub.hot && hub.hot.length) {
    const tags = [];
    st.nukeStocks.slice(0, 3).forEach(x => tags.push(`<span class="sec-tag nuke">💀核按 #${x.rk} ${esc(x.n)} ${Number(x.p).toFixed(1)}%</span>`));
    st.overhotStocks.slice(0, 4).forEach(x => tags.push(`<span class="sec-tag hot">🧨过热 #${x.rk} ${esc(x.n)} 新粉${Number(x.nf).toFixed(0)}%</span>`));
    if (!tags.length) tags.push(`<span class="sec-tag in">✅ 热榜前15无核按/无极端拥挤（共录${hub.hot.length}只）</span>`);
    hotRowHtml = `<div class="hub-sec-row"><span class="hub-lbl">🌡️ 东财热榜情绪仪：</span>${tags.join("")}</div>`;
  }
  el.innerHTML = `
    <div class="hub-top">
      <div class="hub-title">${esc(st.title)}</div>
      <div class="hub-ts">中枢更新 ${esc(tsTxt)} · <a href="javascript:void(0)" onclick="openLaowangHubPage()" style="color:#38bdf8;text-decoration:underline;">去老王更新</a></div>
    </div>
    ${chips.length ? `<div class="hub-macro">${chips.join("")}</div>` : ""}
    ${topHtml}
    ${botHtml}
    ${usHtml}
    ${hotRowHtml}
  `;
}
// ==================== 9:25 集合竞价一锤定音面板（对齐 V15.7 右侧低吸 + 卖10防针） ====================
function toggleAuctionPanel() {
  SHOW_AUCTION_MANUAL = !SHOW_AUCTION_MANUAL;
  if (SHOW_AUCTION_MANUAL) refreshLiveQuotes(true);
  renderAuctionBar();
}
function renderAuctionBar() {
  const el = document.getElementById("auctionBar");
  if (!el) return;
  const ctx = getLiveTimeContext();
  const showIt = SHOW_AUCTION_MANUAL || ctx.timePhase === "CALL_AUCTION";
  if (!showIt) { el.className = "auction-bar"; return; }
  el.className = "auction-bar show";
  const rows = STATE.rows || [];
  const targets = rows.filter(r => isRowHold(r) || r.buy_rank > 0 || r.dragon_rank > 0 || r.pool_type === "BOX_BREAK");
  if (!targets.length) {
    el.innerHTML = `<div class="auc-hd"><span>🔔 9:25 集合竞价一锤定音（V15.7 右侧低吸 + 卖10防针防守）</span><button class="btn-mini btn-gray" onclick="SHOW_AUCTION_MANUAL=false;renderAuctionBar()">收起</button></div><div>当前暂无持仓股或双梯队精选标的。</div>`;
    return;
  }
  const shSt = getLiveShBull20();
  const itemsHtml = targets.slice(0, 8).map(r => {
    const chg = Number(r.change_pct || 0);
    const isH = isRowHold(r);
    const z = getLiveZones(r);
    const px = Number(r.price || 0);
    let cls = "", verdict = "";
    if (isH) {
      const cost = Number(r.hold_cost || 0);
      const pnl = cost > 0 && px > 0 ? ((px - cost) / cost * 100.0) : 0;
      if (chg <= -3.5 || pnl <= -4.5 || (z.stop_line > 0 && px > 0 && px < z.stop_line)) {
        cls = "danger"; verdict = "🚨 触卖10(-4.5%防针损)/竞价核按：9:28挂单抢跑，反抽无力立刻砍！";
      } else if (pnl >= 6.0) {
        cls = "good"; verdict = "🔥 浮盈已破+6%：启动👑卖10移动锁利（守+5%不破拿满T+3吃大肉）！";
      } else {
        verdict = "🛡️ 👑卖10蓝区持有：下方死守-4.5%防针/早保本线，不被短洗吓飞。";
      }
    } else if (!shSt.bull20) {
      cls = "danger"; verdict = `🚫 上证跌破20日线(${shSt.ma20 || "-"})：V15.7总闸空仓，严禁开新仓！`;
    } else {
      if (chg > 1.0) { cls = "danger"; verdict = `🛑 高开>+1.0%：2年实锤高开砸回盲测大亏！严禁追高且放弃不接！`; }
      else if (chg < -3.0) { cls = "danger"; verdict = "🛑 低开<-3.0%核按：放弃低吸，严防接飞刀！"; }
      else if (chg <= -1.0) { cls = "good"; verdict = `🟢 落入-3.0%~+1.0%黄金窗！严禁提前盲挂死单，9:35看分时缩量右侧拐头在绿区(${z.dip_px.toFixed(2)})吃卖一！`; }
      else { verdict = `👀 平开(-1%~+1%黄金窗)：严禁红盘追高，等盘中温和回踩-1.5%(${z.dip_px.toFixed(2)})右侧拐头企稳再吃卖一！`; }
    }
    return `<div class="auc-item ${cls}"><span><b>${isH ? "💼持仓 " : "🎯备选 "}${esc(r.name)}(${esc(r.code)})</b> · 现/开 <b>${px.toFixed(2)}</b> (<b class="${chg>=0?'up':'down'}">${chg>=0?'+':''}${chg.toFixed(2)}%</b>)</span><span>${verdict}</span></div>`;
  }).join("");
  el.innerHTML = `
    <div class="auc-hd">
      <span>🔔 9:25 集合竞价一锤定音（V15.7铁律：绝不竞价追高、不盲挂死单，专等右侧拐头低吸）</span>
      <div><button class="btn-mini btn-amber" onclick="refreshLiveQuotes(true)">1秒强刷竞价</button> <button class="btn-mini btn-gray" onclick="SHOW_AUCTION_MANUAL=false;renderAuctionBar()">收起</button></div>
    </div>
    ${itemsHtml}
  `;
}
function openLaowangHubPage() {
  const backUrl = location.origin + location.pathname;
  localStorage.setItem("DWL_BACK_URL", backUrl);
  location.href = "https://stock.ossec.cn/";
}
function fetchSingleIndustryJsonp(code) {
  return new Promise(resolve => {
    const cStr = String(code).trim();
    const secid = (cStr.startsWith("6") || cStr.startsWith("9")) ? `1.${cStr}` : `0.${cStr}`;
    const cbName = `_dwlInd_${cStr}_${Math.floor(Math.random() * 100000)}`;
    const sc = document.createElement("script");
    let done = false;
    const finish = (val) => {
      if (done) return;
      done = true;
      try { delete window[cbName]; } catch (_) { window[cbName] = undefined; }
      try { sc.remove(); } catch (_) {}
      resolve(val || "");
    };
    const timer = setTimeout(() => finish(""), 4200);
    window[cbName] = (res) => {
      clearTimeout(timer);
      const ind = (res && res.data && res.data.f127) ? String(res.data.f127).trim() : "";
      finish(ind);
    };
    sc.onerror = () => { clearTimeout(timer); finish(""); };
    sc.src = `https://push2.eastmoney.com/api/qt/stock/get?secid=${secid}&fields=f57,f58,f127&cb=${cbName}&_=${Date.now()}`;
    document.head.appendChild(sc);
  });
}
async function fetchIndustriesForPool() {
  if (IND_FETCHING) return;
  const rows = STATE.rows || [];
  if (!rows.length) return;
  const cache = getIndCache(), nowMs = Date.now();
  const missing = [];
  let appliedFromCache = false;
  rows.forEach(r => {
    const c = String(r.code || "").trim();
    const hit = cache[c];
    if (hit && hit.ind && (nowMs - Number(hit.ts || 0)) < IND_TTL_MS) {
      if (r.real_industry !== hit.ind) { r.real_industry = hit.ind; appliedFromCache = true; }
    } else if (!r.real_industry) {
      missing.push(c);
    }
  });
  if (appliedFromCache) { recomputeAndSortAll(); if (!isAnyInputModalOpen()) renderTable(); }
  if (!missing.length) return;
  IND_FETCHING = true;
  try {
    let cur = 0, updated = 0;
    const worker = async () => {
      while (cur < missing.length) {
        const c = missing[cur++];
        const ind = await fetchSingleIndustryJsonp(c);
        if (ind) {
          cache[c] = { ind, ts: Date.now() };
          rows.forEach(r => { if (String(r.code).trim() === c) r.real_industry = ind; });
          updated++;
        }
      }
    };
    await Promise.all(Array.from({ length: Math.min(4, missing.length) }, worker));
    if (updated > 0) {
      saveIndCache(cache);
      recomputeAndSortAll();
      if (!isAnyInputModalOpen()) { renderTable(); updateOpenModalLiveDom(); }
    }
  } finally { IND_FETCHING = false; }
}
// ==================== 近 15 天公告自动扫雷 + 正面催化（东财 JSONP） ====================
function fetchSingleAnnouncementJsonp(code) {
  return new Promise(resolve => {
    const cStr = String(code).trim();
    const cbName = `_dwlAnn_${cStr}_${Math.floor(Math.random() * 100000)}`;
    const sc = document.createElement("script");
    let done = false;
    const finish = (val) => {
      if (done) return;
      done = true;
      try { delete window[cbName]; } catch (_) { window[cbName] = undefined; }
      try { sc.remove(); } catch (_) {}
      resolve(val || { hit: false, pos: false });
    };
    const timer = setTimeout(() => finish({ hit: false, pos: false }), 4500);
    window[cbName] = (res) => {
      clearTimeout(timer);
      try {
        const list = (res && res.data && Array.isArray(res.data.list)) ? res.data.list : [];
        const cutoffMs = Date.now() - 15 * 86400 * 1000;
        let posHit = null;
        for (let i = 0; i < list.length; i++) {
          const it = list[i];
          const title = String(it.title || it.title_ch || "").trim();
          const dtStr = String(it.notice_date || it.display_time || "").slice(0, 10);
          const dtMs = dtStr ? Date.parse(dtStr) : Date.now();
          if (dtMs && dtMs < cutoffMs) continue;
          const mNeg = title.match(ANN_MINE_RE);
          if (mNeg) return finish({ hit: true, pos: false, kw: mNeg[0], title, date: dtStr });
          const mPos = title.match(ANN_POS_RE);
          if (mPos && !posHit) posHit = { hit: false, pos: true, kw: mPos[0], title, date: dtStr };
        }
        if (posHit) return finish(posHit);
      } catch (_) {}
      finish({ hit: false, pos: false });
    };
    sc.onerror = () => { clearTimeout(timer); finish({ hit: false, pos: false }); };
    sc.src = `https://np-anotice-stock.eastmoney.com/api/security/ann?cb=${cbName}&sr=-1&page_size=8&page_index=1&ann_type=A&stock_list=${cStr}&f_node=0&s_node=0&_=${Date.now()}`;
    document.head.appendChild(sc);
  });
}
async function fetchAnnouncementsForPool() {
  if (ANN_FETCHING) return;
  const rows = STATE.rows || [];
  if (!rows.length) return;
  const cache = getAnnCache(), nowMs = Date.now();
  const missing = [];
  let applied = false;
  rows.forEach(r => {
    const c = String(r.code || "").trim();
    const hit = cache[c];
    if (hit && (nowMs - Number(hit.ts || 0)) < ANN_TTL_MS) {
      r._annMine = hit.val; applied = true;
    } else {
      missing.push(c);
    }
  });
  if (applied) { recomputeAndSortAll(); if (!isAnyInputModalOpen()) renderTable(); }
  if (!missing.length) return;
  ANN_FETCHING = true;
  try {
    let cur = 0, updated = 0;
    const worker = async () => {
      while (cur < missing.length) {
        const c = missing[cur++];
        const val = await fetchSingleAnnouncementJsonp(c);
        cache[c] = { val, ts: Date.now() };
        rows.forEach(r => { if (String(r.code).trim() === c) r._annMine = val; });
        updated++;
      }
    };
    await Promise.all(Array.from({ length: Math.min(3, missing.length) }, worker));
    if (updated > 0) {
      saveAnnCache(cache);
      recomputeAndSortAll();
      if (!isAnyInputModalOpen()) { renderTable(); updateOpenModalLiveDom(); }
    }
  } finally { ANN_FETCHING = false; }
}
// ==================== 四层数据时效雷达 & V14 大盘20日线多空总闸横幅 ====================

// ==================== V16.1 7×24 免费突发新闻雷达（东财7×24 JSONP + 新浪7×24 JSONP + 云端镜像三容灾） ====================
const NEWS_MACRO_SWAN_RE = /加征关税|关税大幅上调|贸易战升级|全面制裁|列入实体清单|突发战争|导弹袭击|军事冲突升级|股市熔断|突发停摆|超预期加息|证监会重拳|严查违规配资|IPO大幅提速|流动性骤紧|系统性金融风险/;
const NEWS_MACRO_GOOD_RE = /央行降准|央行降息|下调存款准备金|下调LPR|下调印花税|平准基金|政治局会议.*?(?:资本市场|股市|经济)|国常会.*?(?:重磅|刺激|消费|科技)|超长期特别国债|大基金.*?成立|重磅政策利好/;
const NEWS_STK_SWAN_RE = /立案调查|证监会立案|被留置|采取强制措施|实控人被查|涉嫌违法违规|突发停产|全线停产|安全事故|发生爆炸|发生火灾|产品大规模召回|业绩暴雷|大幅预亏|首亏|商誉大幅减值|清仓式减持|大额减持|股东拟减持|债务违约|银行账户被冻结|退市风险|实施ST|警示函|反倾销调查|出口管制|出口限制|芯片禁令|断供|集采大幅降价|产能过剩预警|监管问询函|下调评级/;
const NEWS_STK_GOOD_RE = /集体涨价|发布涨价函|产品提价|上调出厂价|现货大涨|价格创.*?新高|重大技术突破|全球首创|打破国外垄断|中标.*?亿元|签署.*?重大合同|重大资产重组|重磅并购|资产注入|获批上市|业绩大幅预增|净利润.*?(?:翻倍|预增[5-9]\d%|预增\d{3}%)|扭亏为盈|大额回购|实控人增持|国家财政补贴|部委.*?(?:重磅支持|行动方案|补贴)|订单暴增|产能供不应求|满产满销/;
const NEWS_NEGATION_RE = /辟谣|传闻不实|消息不实|予以否认|否认.*?传闻|尚未签署|未涉及|无直接业务|不构成重大影响|纯属谣言|澄清公告/;
const NEWS_NOISE_RE = /^(?:【?(?:早盘|午间|收盘)播报|龙虎榜|大宗交易|两市融资余额|沪深两市成交额突破|北向资金实时)/;
const NEWS_IND_KW_MAP = {
  "半导体": ["半导体", "芯片", "光刻机", "晶圆", "存储芯片", "封测", "GPU", "算力芯片", "EDA", "电子"],
  "元件": ["PCB", "印制电路板", "覆铜板", "元件", "光模块", "CPO", "消费电子", "光学光电子", "电子元器件"],
  "通信": ["通信设备", "通信服务", "光模块", "CPO", "算力", "5G", "6G", "卫星通信", "数据中心", "服务器"],
  "计算机": ["软件开发", "IT服务", "计算机应用", "计算机设备", "AI", "人工智能", "大模型", "算力", "信创", "鸿蒙", "云计算"],
  "煤炭": ["煤炭", "煤炭开采", "动力煤", "焦煤", "煤矿", "焦炭"],
  "石油": ["油气开采", "石油石化", "原油", "油价", "石油", "天然气", "OPEC", "油气", "炼化", "燃气"],
  "有色金属": ["工业金属", "小金属", "能源金属", "有色金属", "黄金", "金价", "铜价", "铝价", "稀土", "钨", "锑", "锂矿", "碳酸锂", "有色"],
  "贵金属": ["贵金属", "黄金", "金价", "白银"],
  "电池": ["电池", "能源金属", "锂电池", "固态电池", "碳酸锂", "储能", "动力电池", "六氟磷酸锂", "隔膜", "电解液"],
  "电力": ["电力", "电网设备", "电网", "特高压", "火电", "水电", "核电", "绿电", "虚拟电厂"],
  "化工": ["化学制品", "化学原料", "农化制品", "塑料", "化工", "化纤", "MDI", "TDI", "聚氨酯", "钛白粉", "草甘膦", "磷化工", "氟化工", "农药", "化肥", "有机硅"],
  "医药": ["化学制药", "生物制品", "中药", "医疗器械", "医药商业", "医疗服务", "创新药", "集采", "医药", "FDA", "医保谈判", "减肥药"],
  "军工": ["国防军工", "航天航空", "军工", "航天", "航空发动机", "无人机", "低空经济", "商业航天", "船舶"],
  "汽车": ["汽车整车", "汽车零部件", "交运设备", "新能源汽车", "汽车", "自动驾驶", "智驾", "人形机器人", "汽配", "轮胎"],
  "机械设备": ["通用设备", "专用设备", "工程机械", "自动化设备", "人形机器人", "工业母机", "机床", "核电设备", "光伏设备"],
  "光伏": ["光伏设备", "风电设备", "光伏", "硅料", "组件", "逆变器", "风电"],
  "房地产": ["房地产开发", "房地产服务", "房地产", "楼市", "房贷", "土拍", "城中村改造"],
  "白酒": ["酿酒", "白酒", "茅台", "五粮液", "飞天批价", "食品饮料"],
  "证券": ["证券", "多元金融", "保险", "券商", "并购重组", "印花税"],
  "银行": ["国有大型银行", "股份制银行", "城商行", "银行", "存款利率", "LPR", "净息差"],
  "传媒": ["文化传媒", "影视院线", "游戏", "版号", "影视", "票房", "AI应用", "短剧", "传媒"],
  "航运": ["航运港口", "物流", "航运", "集运", "运价", "红海", "港口", "快递"],
  "钢铁": ["钢铁", "水泥", "建材", "螺纹钢", "铁矿石", "粗钢"],
};

let NEWS_RADAR_FETCHING = false;
let NEWS_RADAR_LAST_MS = 0;
let NEWS_RADAR_ALERTS = [];
let NEWS_RADAR_OPEN = false;
let LIVE_LOOP_TICKS = 0;

function expandIndNewsKwsJs(indName) {
  const ind = String(indName || "").trim();
  if (!isValidIndustryName(ind)) return [];
  const clean = ind.replace(/[ⅠⅡ\s]/g, "").replace(/行业$/g, "");
  const out = clean.length >= 2 ? [clean] : [];
  Object.entries(NEWS_IND_KW_MAP).forEach(([gk, kws]) => {
    if (clean.includes(gk) || gk.includes(clean) || kws.slice(0, 8).some(k => k.length >= 2 && (clean.includes(k) || k.includes(clean)))) {
      kws.forEach(k => { if (!out.includes(k)) out.push(k); });
    }
  });
  return out.slice(0, 16);
}

async function fetchEmFastNewsJsonp() {
  const res = await jsonpRequest("https://np-listapi.eastmoney.com/comm/web/getFastNewsList?client=web&biz=web_724&fastColumn=102&sortEnd=&pageSize=35&req_trace=" + Date.now(), "callback", 4500);
  const rows = (res && res.data && Array.isArray(res.data.fastNewsList)) ? res.data.fastNewsList : [];
  return rows.map(x => {
    const title = String((x && x.title) || "").trim();
    const sum = String((x && (x.summary || x.digest)) || "").replace(/<[^>]+>/g, "").trim();
    const text = (title && !sum.includes(title)) ? `【${title}】${sum}` : (sum || title);
    const st = String((x && x.showTime) || "").trim();
    const codes = Array.isArray(x && x.stockList) ? x.stockList.map(s => String(s).replace(/\D/g, "").slice(-6)).filter(s => s.length === 6) : [];
    return {
      id: `em_${(x && x.code) || text.slice(0, 20)}`,
      source: "东财7×24",
      time_hm: st.length >= 16 ? st.slice(5, 16) : st,
      time_full: st,
      title: title || text.slice(0, 42),
      text: text.slice(0, 220),
      important: Number((x && x.titleColor) || 0) >= 2,
      codes,
    };
  }).filter(x => x.text);
}

async function fetchSinaFastNewsJsonp() {
  const res = await jsonpRequest("https://zhibo.sina.com.cn/api/zhibo/feed?page=1&page_size=35&zhibo_id=152&tag_id=0&dire=f&dpc=1", "callback", 4500);
  const rows = (res && res.result && res.result.data && res.result.data.feed && Array.isArray(res.result.data.feed.list)) ? res.result.data.feed.list : [];
  return rows.map(x => {
    const text = String((x && x.rich_text) || "").replace(/<[^>]+>/g, "").trim();
    const st = String((x && x.create_time) || "").trim();
    const tags = Array.isArray(x && x.tag) ? x.tag.map(t => String((t && t.name) || "")) : [];
    const mt = text.match(/^【([^】]{2,50})】/);
    return {
      id: `sina_${(x && x.id) || text.slice(0, 20)}`,
      source: "新浪7×24",
      time_hm: st.length >= 16 ? st.slice(5, 16) : st,
      time_full: st,
      title: mt ? mt[1] : text.slice(0, 42),
      text: text.slice(0, 220),
      important: tags.includes("焦点") || Boolean(x && x.top_value),
      codes: [],
    };
  }).filter(x => x.text);
}

async function fetchCloudNewsSnapshot() {
  try {
    const resp = await fetch("./news_radar.json?_=" + Date.now(), { cache: "no-store" });
    if (resp.ok) {
      const d = await resp.json();
      if (d && Array.isArray(d.items)) return d.items;
    }
  } catch (_) {}
  return [];
}

function classifyAndAttachNewsRadar(rawItems, cloudAlerts) {
  const rows = STATE.rows || [];
  const profCache = getProfCache();
  rows.forEach(r => { r._newsAlert = null; r._newsList = []; });

  const targets = rows.filter(r => isRowHold(r) || isRowT1Buy(r) || isRowT0New(r) || isRowManualOrSmart(r)).map(r => {
    const c = String(r.code || "").trim();
    const nm = String(r.name || c).trim();
    const cleanNm = nm.replace(/^(?:\*?ST|S\*ST|SST|N|C)/, "").trim();
    const role = isRowHold(r) ? "HOLD" : (isRowT1Buy(r) ? "T1_BUY" : (isRowT0New(r) ? "T0_NEW" : "WATCH"));
    const kws = expandIndNewsKwsJs(r.real_industry || "");
    const pObj = r.profile || (profCache[c] && profCache[c].val) || null;
    if (pObj && Array.isArray(pObj.concepts)) {
      pObj.concepts.slice(0, 5).forEach(cn => {
        const sCn = String(cn || "").trim();
        if (sCn.length >= 2 && sCn.length <= 8 && !kws.includes(sCn)) kws.push(sCn);
      });
    }
    return { row: r, code: c, name: nm, cleanNm, role, kws };
  });

  const alerts = [];
  const seenFp = new Set();
  const pushAlert = (a) => {
    const fp = String(a.title || a.text || "").replace(/[\s【】\[\]（）()，。！？：:,.!?]+/g, "").slice(0, 24);
    if (!fp || seenFp.has(fp)) return;
    seenFp.add(fp);
    alerts.push(a);
  };

  (cloudAlerts || []).forEach(ca => {
    if (ca && ca.text && ca.kind) pushAlert(ca);
  });

  (rawItems || []).forEach(it => {
    const text = String(it.text || "").trim();
    if (!text || NEWS_NOISE_RE.test(text)) return;
    const isNeg = NEWS_NEGATION_RE.test(text);
    const mMacBad = text.match(NEWS_MACRO_SWAN_RE);
    const mMacGood = isNeg ? null : text.match(NEWS_MACRO_GOOD_RE);
    const mStkBad = text.match(NEWS_STK_SWAN_RE);
    const mStkGood = isNeg ? null : text.match(NEWS_STK_GOOD_RE);

    const directHits = [], indHits = [];
    const cSet = new Set(it.codes || []);
    targets.forEach(t => {
      if (cSet.has(t.code) || (t.cleanNm.length >= 2 && text.includes(t.cleanNm)) || text.includes(t.code)) {
        directHits.push(t);
      } else {
        const kw = t.kws.find(k => k.length >= 2 && text.includes(k));
        if (kw) indHits.push({ t, kw });
      }
    });

    if (directHits.length && (mStkBad || mStkGood)) {
      const isBad = Boolean(mStkBad);
      const kwHit = isBad ? mStkBad[0] : mStkGood[0];
      const hasHold = directHits.some(x => x.role === "HOLD");
      const hasT1 = directHits.some(x => x.role === "T1_BUY");
      if (isBad || hasHold || hasT1) {
        pushAlert({
          id: it.id, kind: isBad ? "black_swan" : "catalyst", scope: "stock",
          prio: isBad ? (hasHold ? 99 : 94) : (hasHold ? 84 : 76),
          badge: isBad ? `🦢 个股黑天鹅[${kwHit}]` : `🔥 个股超级利好[${kwHit}]`,
          kw: kwHit, source: it.source, time_hm: it.time_hm, time_full: it.time_full,
          title: it.title, text: it.text.slice(0, 150),
          affected: directHits.map(x => ({ code: x.code, name: x.name, role: x.role })),
          action: isBad
            ? (hasHold ? "持仓突发黑天鹅！不等-4.5%止损，优先反抽离场避险！" : "备选股突发黑天鹅！立刻放弃低吸！")
            : (hasHold ? "持仓突发超级利好！启动防卖飞护盾，水上换手格局！" : "备选股突发催化！严禁高开追高！"),
        });
      }
    } else if (indHits.length && (mStkBad || mMacBad || (mStkGood && (it.important || indHits.some(x => x.t.role === "HOLD"))))) {
      const isBad = Boolean(mStkBad || mMacBad);
      const kwHit = isBad ? (mStkBad || mMacBad)[0] : mStkGood[0];
      const hasHold = indHits.some(x => x.t.role === "HOLD");
      const hasT1 = indHits.some(x => x.t.role === "T1_BUY");
      const indKw = indHits[0].kw;
      if (isBad && (hasHold || hasT1)) {
        pushAlert({
          id: it.id, kind: "black_swan", scope: "industry", prio: hasHold ? 92 : 87,
          badge: `🦢 行业黑天鹅[${indKw}·${kwHit}]`,
          kw: kwHit, source: it.source, time_hm: it.time_hm, time_full: it.time_full,
          title: it.title, text: it.text.slice(0, 150),
          affected: indHits.slice(0, 5).map(x => ({ code: x.t.code, name: x.t.name, role: x.t.role })),
          action: hasHold ? `所属行业(${indKw})突发利空，盯紧分时均价防泥沙俱下！` : `所属行业(${indKw})突发利空，今日暂缓低吸！`,
        });
      } else if (!isBad && hasHold) {
        pushAlert({
          id: it.id, kind: "catalyst", scope: "industry", prio: 80,
          badge: `🔥 持仓行业催化[${indKw}·${kwHit}]`,
          kw: kwHit, source: it.source, time_hm: it.time_hm, time_full: it.time_full,
          title: it.title, text: it.text.slice(0, 150),
          affected: indHits.filter(x => x.t.role === "HOLD").slice(0, 5).map(x => ({ code: x.t.code, name: x.t.name, role: x.t.role })),
          action: `持仓行业(${indKw})突发重磅催化，按卖10格局防卖飞！`,
        });
      }
    } else if (mMacBad || (mMacGood && it.important)) {
      const isBad = Boolean(mMacBad);
      const kwHit = isBad ? mMacBad[0] : mMacGood[0];
      pushAlert({
        id: it.id, kind: isBad ? "black_swan" : "catalyst", scope: "macro",
        prio: isBad ? 95 : 82,
        badge: isBad ? `⛈️ 宏观黑天鹅[${kwHit}]` : `☀️ 宏观重磅利好[${kwHit}]`,
        kw: kwHit, source: it.source, time_hm: it.time_hm, time_full: it.time_full,
        title: it.title, text: it.text.slice(0, 150),
        affected: [],
        action: isBad ? "系统性突发利空！管住手降仓避险，持仓严守均价与止损！" : "宏观重磅催化！持仓格局防卖飞，空仓勿盲追高脉冲！",
      });
    }
  });

  alerts.sort((a, b) => (Number(b.prio || 0) - Number(a.prio || 0)) || String(b.time_full || "").localeCompare(String(a.time_full || "")));
  NEWS_RADAR_ALERTS = alerts.slice(0, 12);

  const rowByCode = {};
  rows.forEach(r => { rowByCode[String(r.code || "").trim()] = r; });
  NEWS_RADAR_ALERTS.forEach(a => {
    (a.affected || []).forEach(af => {
      const r = rowByCode[String(af.code || "").trim()];
      if (!r) return;
      r._newsList = r._newsList || [];
      r._newsList.push(a);
      if (!r._newsAlert || (a.kind === "black_swan" && r._newsAlert.kind !== "black_swan") || Number(a.prio || 0) > Number(r._newsAlert.prio || 0)) {
        r._newsAlert = a;
      }
    });
  });
}

function toggleNewsRadarList() {
  NEWS_RADAR_OPEN = !NEWS_RADAR_OPEN;
  renderNewsRadarBar();
}

function renderNewsRadarBar() {
  const bar = document.getElementById("newsRadarBar");
  if (!bar) return;
  if (!NEWS_RADAR_ALERTS.length) {
    bar.className = "news-radar-bar";
    bar.innerHTML = "";
    return;
  }
  const swanCnt = NEWS_RADAR_ALERTS.filter(x => x.kind === "black_swan").length;
  const catCnt = NEWS_RADAR_ALERTS.length - swanCnt;
  const top = NEWS_RADAR_ALERTS[0];
  const barCls = swanCnt > 0 ? "swan" : "catalyst";
  const headTxt = swanCnt > 0
    ? `🦢 突发黑天鹅预警(${swanCnt}条${catCnt ? `/利好${catCnt}` : ""})：${top.title}`
    : `🔥 突发重磅催化(${catCnt}条)：${top.title}`;
  const itemsHtml = NEWS_RADAR_ALERTS.slice(0, 8).map(a => {
    const isSwan = a.kind === "black_swan";
    const affBtns = (a.affected || []).map(x => `<button type="button" class="nr-stk-btn" onclick="event.stopPropagation();openBriefModal('${esc(x.code)}')">${esc(x.name)}</button>`).join("");
    return `<div class="nr-item ${isSwan ? 'swan' : 'catalyst'}">
      <div class="nr-meta">
        <span class="nr-tag ${isSwan ? 'swan' : 'catalyst'}">${esc(a.badge || (isSwan ? "黑天鹅" : "超级利好"))}</span>
        <span style="color:#64748b;">${esc(a.source || "7×24")} · ${esc(a.time_hm || "")}</span>
        ${affBtns}
      </div>
      <div>${esc(a.text || a.title)}</div>
      <div style="margin-top:2px;font-weight:700;color:${isSwan ? '#b91c1c' : '#15803d'};">👉 ${esc(a.action || "")}</div>
    </div>`;
  }).join("");
  bar.className = `news-radar-bar show ${barCls}`;
  bar.innerHTML = `
    <div class="nr-head" onclick="toggleNewsRadarList()">
      <span class="nr-head-main">${esc(headTxt)}</span>
      <span style="font-size:11px;white-space:nowrap;flex-shrink:0;">${NEWS_RADAR_OPEN ? "收起 ▴" : "展开 ▾"}</span>
    </div>
    <div class="nr-list ${NEWS_RADAR_OPEN ? 'open' : ''}">
      ${itemsHtml}
      <div style="display:flex;justify-content:space-between;align-items:center;font-size:10.8px;color:#64748b;">
        <span>已自动碰撞你的持仓 / T+1可买 / T0新选与宏观核弹</span>
        <button type="button" class="sec-pill-btn" onclick="event.stopPropagation();fetchLiveNewsRadar(true)">🔄 刷快讯</button>
      </div>
    </div>
  `;
}

async function fetchLiveNewsRadar(force=false) {
  if (NEWS_RADAR_FETCHING) return;
  if (!force && (Date.now() - NEWS_RADAR_LAST_MS) < 120000) return;
  NEWS_RADAR_FETCHING = true;
  try {
    const [cloudItems, emItems, sinaItems] = await Promise.all([
      fetchCloudNewsSnapshot(),
      fetchEmFastNewsJsonp(),
      fetchSinaFastNewsJsonp(),
    ]);
    const combined = [].concat(emItems || [], sinaItems || []);
    classifyAndAttachNewsRadar(combined, cloudItems);
    NEWS_RADAR_LAST_MS = Date.now();
    renderNewsRadarBar();
    if (!isAnyInputModalOpen()) {
      renderTable();
      if (OPEN_CHART_CODE) updateOpenModalLiveDom();
    }
  } catch (e) {
    console.log("7x24新闻雷达刷新跳过:", e && e.message);
  } finally {
    NEWS_RADAR_FETCHING = false;
  }
}

function renderFreshnessBar() {
  const wb = document.getElementById("weatherBar");
  const wm = document.getElementById("weatherMainTxt");
  const ws = document.getElementById("weatherSubTxt");
  if (!wb || !wm || !ws) return;
  const shSt = getLiveShBull20();
  const mb = STATE.market_breadth || {};
  const scis = getMarketScissorState();
  const rows = STATE.rows || [];
  const t0NeedLw = rows.filter(r => isRowNeedLwInDrawer(r) || (isRowT0New(r) && !hasAnyLwValueJs(r))).length;
  const ma3Val = mb.ma3_up_ratio != null ? Number(mb.ma3_up_ratio) : (mb.up_ratio != null ? Number(mb.up_ratio) : null);
  const brStr = mb.total ? `涨${mb.up_ratio}%${ma3Val != null ? ` · 3日均${ma3Val.toFixed(0)}%` : ""}` : "广度待扫";
  let cls = "warm", mainTxt = "";
  if (!shSt.bull20) {
    cls = "diverge"; mainTxt = `🔴 大盘破20日线(${shSt.ma20.toFixed(0)}) · 强制空仓 ｜ ${brStr}`;
  } else if (mb.is_diverge) {
    cls = "diverge"; mainTxt = `🔴 分化绞肉市(${brStr}) · 锁死买区`;
  } else if (scis.active) {
    cls = "freeze"; mainTxt = `🟡 权重剪刀差(上证托盘/小盘弱) · 半仓 ｜ ${brStr}`;
  } else if (isEffectiveFreezeJs(mb)) {
    cls = "freeze"; mainTxt = `🟡 多头冰点(${brStr}) · 仅轻仓试极品`;
  } else {
    cls = "warm"; mainTxt = `🟢 20日线上暖盘(${brStr}) · 正常开仓`;
  }
  wb.className = `weather-bar ${cls}`;
  wm.textContent = mainTxt;
  const lwBadge = t0NeedLw > 0 ? `⚡今日新选${t0NeedLw}只待验老王` : "✅新选老王已验";
  ws.textContent = `${lwBadge} ｜ 现价 ${LAST_LIVE_TIME}`;
  const btnLw = document.getElementById("btnSmartLw");
  if (btnLw) btnLw.textContent = t0NeedLw > 0 ? `⚡ 验老王(${t0NeedLw})` : "⚡ 验老王";
}
function hasAnyLwValueJs(r) {
  return Boolean(r && ((r.lw_mingpan != null && String(r.lw_mingpan).trim() !== "") || (r.lw_anpan != null && String(r.lw_anpan).trim() !== "")));
}
function getMarketScissorState() {
  const shP = LIVE_MKT.shPct != null ? Number(LIVE_MKT.shPct) : (STATE.sh_pct != null ? Number(STATE.sh_pct) : null);
  const z1000P = LIVE_MKT.zz1000Pct != null ? Number(LIVE_MKT.zz1000Pct) : null;
  if (shP == null || z1000P == null || isNaN(shP) || isNaN(z1000P)) {
    return { active: false, shPct: shP, zz1000Pct: z1000P, diff: 0, text: "" };
  }
  const diff = Math.round((shP - z1000P) * 100) / 100;
  const active = (diff >= 1.2 && z1000P <= -0.8) || (shP >= 0 && z1000P <= -1.2);
  const text = active ? `权重护盘剪刀差(上证${shP >= 0 ? "+" : ""}${shP.toFixed(2)}% vs 中证1000 ${z1000P.toFixed(2)}%)` : "";
  return { active, shPct: shP, zz1000Pct: z1000P, diff, text };
}
function renderBreadthBar() {
  const el = document.getElementById("breadthBar");
  if (!el) return;
  const mb = STATE.market_breadth || {};
  const shSt = getLiveShBull20();
  const scis = getMarketScissorState();
  const ma20Txt = shSt.ma20 > 0 ? `上证 ${shSt.sh.toFixed(1)} vs 20日线 ${shSt.ma20.toFixed(1)}` : "上证20日线监测中";
  const z1000Txt = scis.zz1000Pct != null ? ` · 中证1000 ${scis.zz1000Pct >= 0 ? "+" : ""}${scis.zz1000Pct.toFixed(2)}%` : "";
  const ma3Val = mb.ma3_up_ratio != null ? Number(mb.ma3_up_ratio) : (mb.up_ratio != null ? Number(mb.up_ratio) : null);
  const ma3Txt = ma3Val != null ? ` · 3日广度均 ${ma3Val.toFixed(1)}%` : "";
  const bTxt = mb.total ? `上涨 ${mb.up_ratio}%${ma3Txt}（涨${mb.up_cnt}/跌${mb.down_cnt} · 涨停${mb.zt_cnt}/跌停${mb.dt_cnt}）` : "等待全扫广度";
  const tp = parseTsParts(mb.ts);
  const tsTxt = tp ? tp.hmStr : "";
  if (!shSt.bull20) {
    el.className = "breadth-bar show diverge";
    el.innerHTML = `<span>🚫 <b>V15.7总闸红灯·大盘跌破20日线（强制空仓）</b>：${ma20Txt}${z1000Txt} ｜ ${bTxt}</span><span>🛑 破20线自动锁死所有自动股绿买区！</span>`;
  } else if (mb.is_diverge) {
    el.className = "breadth-bar show diverge";
    el.innerHTML = `<span>🚫 <b>V15.7红灯·分化绞肉机（28~45%禁开新仓）</b>：${ma20Txt}${z1000Txt} ｜ ${bTxt}</span><span>🛑 V15.7验真分化市通杀：已锁死绿买区，管住手空仓等暖盘（${tsTxt}）</span>`;
  } else if (scis.active) {
    el.className = "breadth-bar show freeze";
    el.innerHTML = `<span>⚠️ <b>V15.7剪刀差预警·权重护盘/小盘失血（防假暖盘）</b>：${ma20Txt}${z1000Txt} ｜ ${bTxt}</span><span>🛡️ 银行/权重托指数但中小盘走弱：自动降仓半档，严禁盲目挂单低吸（${tsTxt}）</span>`;
  } else if (isEffectiveFreezeJs(mb)) {
    el.className = "breadth-bar show freeze";
    el.innerHTML = `<span>⚠️ <b>V15.7黄灯·多头内冰点（谨防接飞刀）</b>：${ma20Txt}${z1000Txt} ｜ ${bTxt}</span><span>🛡️ 仅限极轻仓试错极品「低灯启/突」次日右侧拐头确认低吸（${tsTxt}）</span>`;
  } else if (ma3Val != null && ma3Val < 45.0) {
    el.className = "breadth-bar show freeze";
    el.innerHTML = `<span>🟡 <b>V15.7黄绿灯·当日转暖但3日广度均(${ma3Val.toFixed(1)}%)未站45%</b>：${ma20Txt}${z1000Txt} ｜ ${bTxt}</span><span>🛡️ 建议半仓试水Top1~3精选非亏，次日开盘-3%~+1%内等右侧拐头吃卖一（${tsTxt}）</span>`;
  } else {
    el.className = "breadth-bar show warm";
    el.innerHTML = `<span>🟢 <b>V15.7满血绿灯·20线上 + 3日广度强暖盘</b>：${ma20Txt}${z1000Txt} ｜ ${bTxt}</span><span>👑 黄金纪律：每天分仓Top1~3非亏，等右侧拐头吃卖一 + 👑主力卖10(-4.5%防针/T+3) / 🎯高胜率卖7(+3%卖半)（${tsTxt}）</span>`;
  }
}
function normalizePoolTypeJs(ptRaw) {
  const pt = String(ptRaw || "DIAG");
  if (pt === "LOW_QI" || pt === "DI_TO_QI" || pt === "BOX_BREAK" || pt === "DRAGON" || pt === "KW_RES" || pt === "COIL_PREP") return pt;
  return "DIAG";
}
function isT1DipWatchRow(r) {
  if (!r) return false;
  const pt = normalizePoolTypeJs(r.pool_type);
  if (!V156_ELITE_POOLS.includes(pt)) return false;
  if (r.is_t1_dip_watch) return true;
  const td = String(r.signal_date || r.tech_date || STATE.tech_date || "").trim();
  if (!td) return false;
  const nowP = getBjPartsNow();
  // 关键修复：工作日 00:00~09:15 盘前腾讯 LIVE_QUOTE_DATE 仍是昨日，直接用北京自然交易日日期把昨日选出票归入「今日可买 T+1」！
  const refCurDate = (LIVE_QUOTE_DATE && LIVE_QUOTE_DATE > td)
    ? LIVE_QUOTE_DATE
    : ((nowP.dow >= 1 && nowP.dow <= 5 && nowP.dateStr > td) ? nowP.dateStr : "");
  if (refCurDate && refCurDate > td) {
    const d1 = Date.parse(refCurDate), d0 = Date.parse(td);
    if (!isNaN(d1) && !isNaN(d0) && (d1 - d0) <= 5 * 86400000) return true;
  }
  return false;
}
function getLiveZones(r) {
  const price = Number(r.price || 0);
  const pt = normalizePoolTypeJs(r.pool_type);
  const z0 = (r.zones && typeof r.zones === "object") ? r.zones : null;
  if (pt === "COIL_PREP") {
    const trig = Math.round(Math.max(Number((z0 && z0.trigger_price) || r.trigger_price || r.price_bo || (price * 1.03)), 0.01) * 100) / 100;
    const floor = Math.round(Math.max(Number((z0 && z0.box_floor) || r.box_floor || r.price_stop || (price * 0.94)), 0.01) * 100) / 100;
    const sellLo = Math.round(trig * 1.035 * 100) / 100;
    const sellHi = Math.round(trig * 1.060 * 100) / 100;
    return {
      is_prep: true, trigger_price: trig, box_floor: floor, dip_px: trig,
      stop_line: floor, buy_lo: Math.round(trig * 0.996 * 100) / 100, buy_hi: trig,
      sell_lo: sellLo, sell_hi: sellHi, hard_res: null, res_is_hard: false, hard_dist_pct: null,
      buy_timing: `🔭 预备池暂不推荐买入：只盯箱顶点火价 ${trig.toFixed(2)}（放量站上自动晋升一梯队箱体倍阳），严禁在底部做小T！`,
      sell_timing: `🔴 箱底淘汰红线 ${floor.toFixed(2)}：跌破箱底自动淘汰；晋升一梯队成交后再切换 V15.7 👑卖10`,
    };
  }
  const t1Mode = isT1DipWatchRow(r);
  const refClose = Number((t1Mode && r.signal_close) ? r.signal_close : (r.tech_close || price || 0));
  const baseStop = Number((t1Mode && r.signal_stop) ? r.signal_stop : ((z0 && Number(z0.stop_line) > 0) ? z0.stop_line : (r.price_stop || (refClose > 0 ? refClose * 0.955 : 0))));
  const dipPx = refClose > 0 ? Math.round(refClose * 0.985 * 100) / 100 : (price > 0 ? Math.round(price * 0.985 * 100) / 100 : 0);
  const dipRealPx = dipPx > 0 ? Math.round(dipPx * 1.0025 * 100) / 100 : 0;
  // V15.7 卖10防针止损：-4.5%（0.955），专治水下瞬时插针洗出
  let stopLine = dipPx > 0 ? Math.min(dipPx * 0.955, baseStop > 0 ? Math.max(baseStop, dipPx * 0.945) : dipPx * 0.955) : baseStop;
  let buyLo = Math.max(stopLine * 1.012, dipPx > 0 ? dipPx * 0.992 : baseStop * 1.01);
  let buyHi = Math.max(buyLo * 1.006, dipPx > 0 ? dipPx * 1.006 : buyLo * 1.015);
  let sellLo = Math.max(buyHi * 1.028, dipPx > 0 ? dipPx * 1.030 : (z0 && Number(z0.sell_lo) > 0 ? Number(z0.sell_lo) : buyHi * 1.035));
  let sellHi = Math.max(sellLo * 1.028, dipPx > 0 ? dipPx * 1.060 : sellLo * 1.03);
  stopLine = Math.round(Math.max(stopLine, 0.01) * 100) / 100;
  buyLo = Math.round(Math.max(buyLo, stopLine * 1.005) * 100) / 100;
  buyHi = Math.round(Math.max(buyHi, buyLo * 1.005) * 100) / 100;
  sellLo = Math.round(Math.max(sellLo, buyHi * 1.005) * 100) / 100;
  sellHi = Math.round(Math.max(sellHi, sellLo * 1.005) * 100) / 100;
  const hardRes = (z0 && Number(z0.hard_res) > 0) ? Number(z0.hard_res) : (Number(r.hard_res || 0) > 0 ? Number(r.hard_res) : null);
  const resIsHard = Boolean((z0 && z0.res_is_hard) || r.res_is_hard);
  const hardDistPct = (price > 0 && hardRes && hardRes > 0) ? Math.round(((hardRes - price) / price * 100.0) * 100) / 100 : (resIsHard && price > 0 ? Math.round(((sellLo - price) / price * 100.0) * 100) / 100 : null);
  const beArm25Px = Math.round((dipPx || buyHi) * 1.025 * 100) / 100;
  const split30Px = Math.round((dipPx || buyHi) * 1.030 * 100) / 100;
  const dip20Px = refClose > 0 ? Math.round(refClose * 0.980 * 100) / 100 : Math.round((dipPx || buyHi) * 0.995 * 100) / 100;
  return {
    is_prep: false, is_t1_watch: t1Mode, sig_close: refClose,
    dip_px: dipPx || buyHi, dip_real_px: dipRealPx || dipPx || buyHi, dip20_px: dip20Px,
    be_arm25_px: beArm25Px, split30_px: split30Px, split25_px: split30Px,
    stop_line: stopLine, buy_lo: buyLo, buy_hi: buyHi, sell_lo: sellLo, sell_hi: sellHi,
    hard_res: hardRes, res_is_hard: resIsHard, hard_dist_pct: hardDistPct,
    buy_timing: t1Mode
      ? `🎯 T+1今日低吸守护：开盘须在-3.0%~+1.0%内，回踩-1.5%(${(dipPx || buyHi).toFixed(2)})后等右侧拐头吃卖一(约${(dipRealPx || dipPx).toFixed(2)})，严禁盲挂死单接飞刀`
      : `V15.7买法2：次日开盘在-3.0%~+1.0%内（严禁T0尾盘追高），等踩-1.5%(${(dipPx || buyHi).toFixed(2)})右侧拐头企稳主动吃卖一`,
    sell_timing: `👑 默认卖10(-4.5%防针3日版)：-4.5%止损 / 冲+2.5%(${beArm25Px.toFixed(2)})收+0.5%次日保本 / 见雷落破提前撤 / 冲+6%锁+5% / T+3清 ｜ 🎯 高胜率卖7：冲+3.0%(${split30Px.toFixed(2)})先卖半，余半次日保本(+7%/T+3清)`,
  };
}
function evaluatePriceAction(r, ctx) {
  const z = getLiveZones(r);
  const price = Number(r.price || 0);
  const pt = normalizePoolTypeJs(r.pool_type);
  const dayHigh = Math.max(Number(r.day_high || 0), price);
  const dayLow = Number(r.day_low || 0) > 0 ? Math.min(Number(r.day_low), price) : price;
  const openP = Number(r.day_open || 0) > 0 ? Number(r.day_open) : price;
  const chg = Number(r.change_pct || 0);
  const vwapHold = (r.vwap_hold !== false);
  const isZt = Boolean(r.is_zt) || chg >= 9.75;
  const todayRes = Number(r.today_res || z.sell_lo || 0);
  const amp = Math.max(dayHigh - dayLow, 0.001);
  const liveUpperShd = (dayHigh > dayLow) ? ((dayHigh - Math.max(openP, price)) / amp) : 0;
  const dropFromHighPct = (dayHigh > 0 && price > 0) ? ((dayHigh - price) / dayHigh * 100.0) : 0;
  const upsidePct = (price > 0 && z.sell_lo > 0) ? ((z.sell_lo - price) / price * 100.0) : null;
  const downsidePct = (price > 0 && z.stop_line > 0) ? ((price - z.stop_line) / price * 100.0) : null;
  let liveRR = null;
  if (upsidePct !== null && downsidePct !== null) {
    if (downsidePct <= 0.1 || upsidePct <= 0) liveRR = 0.0;
    else liveRR = Math.round((upsidePct / Math.max(downsidePct, 1.5)) * 100) / 100;
  } else if (r.rr != null) {
    liveRR = Number(r.rr);
  }
  let zoneLoc = "in-hold", zoneLocTxt = "📍蓝区持股/等绿盘";
  if (price > 0) {
    if (price < z.stop_line) { zoneLoc = "in-stop"; zoneLocTxt = "📍已破红线止损"; }
    else if (price <= z.buy_hi) { zoneLoc = "in-buy"; zoneLocTxt = "📍已入-1.5%绿买区"; }
    else if (price >= z.sell_lo) { zoneLoc = "in-sell"; zoneLocTxt = "📍入橙区移动锁利"; }
  }
  let state = "NORMAL_GOOD", tag = "✅ 动量正常·挂绿区等踩", shortDesc = "次日回踩-1.5%绿买区低吸";
  let blockChase = false, liveFuse = false, fuseReason = "";
  if (price <= 0) {
    return { z, zoneLoc, zoneLocTxt, state: "NO_DATA", tag: "等待行情", shortDesc: "-", upsidePct: null, downsidePct: null, liveRR: null, hardDistPct: null, blockChase: false, liveFuse: false, fuseReason: "", weakMomentum: false };
  }
  if (price < z.stop_line) {
    state = "BELOW_STOP"; tag = "🚨 跌破红色止损区"; shortDesc = `现价 ${price.toFixed(2)} 已破卖10防针止损线 ${z.stop_line.toFixed(2)}，严禁接飞刀`; blockChase = true; liveFuse = true; fuseReason = shortDesc;
  } else if (!isZt && todayRes > 0 && dayHigh >= todayRes * 1.005 && price < todayRes && !vwapHold) {
    state = "FAKE_BO"; tag = "🛑 实时假突破熔断"; shortDesc = `盘中刺穿压力 ${todayRes.toFixed(2)} 后砸回且破均价，诱多严禁接盘`; blockChase = true; liveFuse = true; fuseReason = shortDesc;
  } else if (!isZt && ctx && ctx.isLive && ctx.timePhase !== "CALL_AUCTION" && dropFromHighPct >= 2.5 && liveUpperShd >= 0.42) {
    state = "LONG_SHD_TRAP"; tag = "⚠️ 实时长上影诱多"; shortDesc = `较日高 ${dayHigh.toFixed(2)} 回落 ${dropFromHighPct.toFixed(1)}% 且上影占 ${(liveUpperShd * 100).toFixed(0)}%，抛压重勿追`; blockChase = true; liveFuse = true; fuseReason = shortDesc;
  } else if (pt === "COIL_PREP") {
    if (price < z.box_floor) {
      state = "BELOW_STOP"; tag = "🚨 跌破箱底·淘汰"; shortDesc = `现价 ${price.toFixed(2)} 已跌破20日箱底红线 ${z.box_floor.toFixed(2)}，移出蓄势预备池`; blockChase = true; liveFuse = true; fuseReason = shortDesc; zoneLoc = "in-stop"; zoneLocTxt = "📍已破箱底淘汰";
    } else if (price >= z.trigger_price) {
      state = "PREP_IGNITE"; tag = "⚡ 触箱顶点火价·待放量晋升"; shortDesc = `现价已触20日箱顶点火价 ${z.trigger_price.toFixed(2)}，若放量>=1.65倍站稳将自动晋升一梯队箱体倍阳`; blockChase = false; zoneLoc = "in-buy"; zoneLocTxt = "📍已触箱顶点火价";
    } else {
      state = "PREP_COIL"; tag = "🔭 箱体压紧蓄势中"; shortDesc = `20日箱内压紧蓄势（只观察不做T），突破 ${z.trigger_price.toFixed(2)} 点火晋升，跌破 ${z.box_floor.toFixed(2)} 淘汰`; blockChase = false; zoneLoc = "in-hold"; zoneLocTxt = "📍箱内蓄势(禁做T)";
    }
  } else if (V156_ELITE_POOLS.includes(pt)) {
    const t1Mode = isT1DipWatchRow(r);
    if (t1Mode) {
      const sigC = Number(z.sig_close || r.signal_close || r.tech_close || price);
      const t1OpenPct = (openP > 0 && sigC > 0) ? ((openP - sigC) / sigC * 100.0) : chg;
      if (t1OpenPct < -3.0) {
        state = "T1_NUKE_SKIP"; tag = "🛑 T+1低开核按(<-3.0%)·放弃"; shortDesc = `次日低开 ${t1OpenPct.toFixed(1)}% 低于-3.0%红线，放弃低吸防接飞刀`; blockChase = true; liveFuse = true; fuseReason = shortDesc; zoneLoc = "in-stop"; zoneLocTxt = "🛑 低开核按·今日放弃";
      } else if (t1OpenPct > 1.0) {
        state = "T1_HIGH_OPEN"; tag = "🛑 T+1高开>+1.0%·放弃接砸"; shortDesc = `次日高开 +${t1OpenPct.toFixed(1)}%>+1.0%（2年盲测高开砸回大亏），严禁追高且砸回绿区也放弃不接`; blockChase = true; zoneLoc = "in-stop"; zoneLocTxt = "🛑 高开超窗·今日放弃";
      } else if (price <= z.dip_px * 1.006) {
        state = "T1_DIP_HIT"; tag = "🟢 T+1已入-1.5%温和绿买区！"; shortDesc = `开盘(${t1OpenPct.toFixed(1)}%)落入黄金窗并回踩-1.5%(${z.dip_px.toFixed(2)})！确认缩量企稳+老王无出货即可低吸`; blockChase = false; zoneLoc = "in-buy"; zoneLocTxt = "📍T+1已达绿买区";
      } else {
        state = "T1_DIP_WAIT"; tag = "🎯 T+1守护·等回踩-1.5%"; shortDesc = `昨日王牌信号，今日开盘合格，盯紧回踩昨收-1.5%绿买区(${z.dip_px.toFixed(2)})低吸，勿红盘追`; blockChase = false; zoneLoc = "in-hold"; zoneLocTxt = "📍T+1等踩-1.5%";
      }
    } else {
      state = "TIER1_SNIPER";
      tag = pt === "LOW_QI" ? "👑 头牌·低灯启(T日)" : (pt === "DI_TO_QI" ? "🔥 主力·底→启(T日)" : (pt === "KW_RES" ? `⚡ 王牌·${r.hit_word || "共振"}(T日)` : "📦 箱体倍阳(T日)"));
      shortDesc = `今日刚出信号(今日不买)！明早开盘-3.0%~+1.0%内等踩明日绿买区(${z.dip_px.toFixed(2)})右侧拐头再吸`;
      blockChase = false;
      // 彻底消除上下打架：T日绿吸价是明天的预案价，今天绝不把现价标成「已入绿买区」！
      zoneLoc = "in-hold";
      zoneLocTxt = "📅 今日出信号·明日生效";
    }
  } else if (pt === "DRAGON") {
    state = isZt ? "DRAGON_LOCK" : "DRAGON_BOMB";
    tag = isZt ? "🚀 二梯队·低位龙头" : (vwapHold ? "🟠 炸板回踩均价" : "🚨 炸板破均价");
    shortDesc = isZt ? `须经老王终审，次日切忌竞价追高，回踩绿区(${z.dip_px.toFixed(2)})或强承接轻试` : "涨停已打开，严盯分时均价";
    blockChase = !isZt;
    if (!isZt && !vwapHold) { liveFuse = true; fuseReason = "炸板并跌破分时均价，立刻放弃"; }
  } else if (!isZt && chg >= 5.5) {
    state = "OVER_EXTENDED"; tag = "🟠 今日涨急·等回踩绿区"; shortDesc = `今日已涨 +${chg.toFixed(1)}%，V14铁律严禁红盘追高，等次日回踩-1.5%绿区(${z.dip_px.toFixed(2)})`; blockChase = true;
  } else if (liveRR !== null && liveRR >= RR_WEAK_MOM) {
    state = "WEAK_MOMENTUM"; tag = "⚠️ 弱动量(赔率≥1.20)"; shortDesc = `V14实锤：高赔率(${liveRR.toFixed(2)})多为缺资金超跌弱票(胜率<37%)，禁占精选`; blockChase = false;
  } else if (price <= z.buy_hi) {
    state = "GOLDEN_DIP"; tag = "🟢 已入-1.5%绿买区"; shortDesc = `现价落在绿买区 ${z.buy_lo.toFixed(2)}~${z.buy_hi.toFixed(2)}，确认未放量砸盘即可低吸`; blockChase = false;
  } else {
    state = "NORMAL_GOOD"; tag = (liveRR !== null && liveRR < RR_NORMAL_OK) ? "🔥 强动量(<0.75)" : "✅ 正常动量(0.75~1.20)"; shortDesc = `动量合格，次日挂单-1.5%绿买区(${z.dip_px.toFixed(2)})等回踩低吸`; blockChase = false;
  }
  const weakMomentum = Boolean(!V156_ELITE_POOLS.includes(pt) && pt !== "DRAGON" && liveRR !== null && liveRR >= RR_WEAK_MOM);
  return { z, zoneLoc, zoneLocTxt, state, tag, shortDesc, upsidePct, downsidePct, liveRR, hardDistPct: z.hard_dist_pct, blockChase, liveFuse, fuseReason, weakMomentum };
}
function getHoldCache() {
  let out = {};
  try { const raw2 = JSON.parse(localStorage.getItem(HOLD_CACHE_KEY) || "null"); if (raw2 && typeof raw2 === "object") out = raw2; } catch (_) {}
  try {
    const raw1 = JSON.parse(localStorage.getItem(OLD_HOLD_KEY) || "null");
    if (raw1 && typeof raw1 === "object") {
      let migrated = false;
      Object.entries(raw1).forEach(([k, v]) => {
        if (!(k in out)) { out[k] = (v === -1) ? { cleared: true } : (Number(v) > 0 ? { cost: Number(v), peak: Number(v), dd: 3.5 } : out[k]); migrated = true; }
      });
      if (migrated) saveHoldCache(out);
      localStorage.removeItem(OLD_HOLD_KEY);
    }
  } catch (_) {}
  return out;
}
function saveHoldCache(mapObj) { try { localStorage.setItem(HOLD_CACHE_KEY, JSON.stringify(mapObj || {})); } catch (_) {} }
// 检测是否昨日收盘涨停（用于自动开启「昨涨停防卖飞双仓护盾」，避免红太阳类水上换手洗盘被吓跑）
function isPrevLimitUp(r) {
  if (!r) return false;
  if (r.prev_is_zt === true) return true;
  const cStr = String(r.code || "").trim();
  const ch = CHARTS_MAP && CHARTS_MAP[cStr];
  if (ch && Array.isArray(ch.ohlc) && ch.ohlc.length >= 3 && Array.isArray(ch.dates)) {
    const lastD = String(ch.dates[ch.dates.length - 1] || "");
    const todayMmdd = (LIVE_QUOTE_DATE || getBjPartsNow().dateStr || "").slice(5, 10);
    // 如果最后一根K线是今天，则昨天是 -2、前天是 -3；如果最后一根是昨天，则昨天是 -1、前天是 -2
    const idxYest = (lastD === todayMmdd) ? (ch.ohlc.length - 2) : (ch.ohlc.length - 1);
    const idxPrev2 = idxYest - 1;
    if (idxPrev2 >= 0) {
      const yBar = ch.ohlc[idxYest], p2Bar = ch.ohlc[idxPrev2];
      const yClose = Number(yBar[1] || 0), yHigh = Number(yBar[3] || 0), p2Close = Number(p2Bar[1] || 0);
      if (p2Close > 0 && yClose > 0 && ((yClose - p2Close) / p2Close) >= 0.095 && Math.abs(yClose - yHigh) <= Math.max(0.015, yClose * 0.002)) {
        return true;
      }
    }
  }
  return false;
}

// 严格 1:1 对齐 forward_tracker.py：必须老王验资通过（明暗双入/明砸暗吸）+ 综合分≥90 才算达标最终池
function isLwVerifiedForTop90Js(r) {
  if (!r) return false;
  const rk = Number(r.rank_score ?? r.focus_score ?? 0);
  if (rk < 90) return false;
  const mpW = parseToWan(r.lw_mingpan), apW = parseToWan(r.lw_anpan);
  if (isNaN(mpW) && isNaN(apW)) return false;
  const m = isNaN(mpW) ? 0 : mpW, a = isNaN(apW) ? 0 : apW;
  return a > 0 && ((m > 0) || (m + a >= 0) || (a >= Math.abs(m) * 0.55));
}

// A股主板异动监管红线距离检测（基于近3日/近10日涨幅：防撞3日偏离20%或10日100%监管重点监控）
function calcAnomalyRisk(s) {
  const cStr = String((s && s.code) || "").trim();
  const ch = CHARTS_MAP && CHARTS_MAP[cStr];
  const curPx = Number((s && s.price) || 0);
  if (!ch || !Array.isArray(ch.ohlc) || ch.ohlc.length < 5 || !(curPx > 0)) {
    return { level: "none", g3: null, g10: null, msg: "" };
  }
  const ohlc = ch.ohlc;
  const n = ohlc.length;
  const lastD = Array.isArray(ch.dates) ? String(ch.dates[n - 1] || "") : "";
  const todayMmdd = (LIVE_QUOTE_DATE || getBjPartsNow().dateStr || "").slice(5, 10);
  const endOffset = (lastD === todayMmdd) ? 1 : 0;
  const idx3 = n - 1 - endOffset - 2; // 3个交易日前收盘基准
  const idx10 = n - 1 - endOffset - 9; // 10个交易日前收盘基准
  const base3 = idx3 >= 0 ? Number(ohlc[idx3][1] || 0) : 0;
  const base10 = idx10 >= 0 ? Number(ohlc[idx10][1] || 0) : 0;
  const g3 = base3 > 0 ? Math.round(((curPx / base3 - 1.0) * 100.0) * 10) / 10 : null;
  const g10 = base10 > 0 ? Math.round(((curPx / base10 - 1.0) * 100.0) * 10) / 10 : null;
  if ((g3 != null && g3 >= 23.0) || (g10 != null && g10 >= 85.0)) {
    return { level: "high", g3, g10, msg: `逼近主板异动监管红线（3日${g3 != null ? "+" + g3 + "%" : "-"} / 10日${g10 != null ? "+" + g10 + "%" : "-"}），谨防监管函与核按钮` };
  }
  if ((g3 != null && g3 >= 18.0) || (g10 != null && g10 >= 65.0)) {
    return { level: "warn", g3, g10, msg: `短线连涨较陡（3日${g3 != null ? "+" + g3 + "%" : "-"} / 10日${g10 != null ? "+" + g10 + "%" : "-"}），接近主板3日异动偏离区，勿追高` };
  }
  return { level: "none", g3, g10, msg: "" };
}

// 单一总司令开关：严格判定「今天此时」是否真的允许触发绿买区低吸（彻底消除标尺/分时图/表格与顶部结论打架！）
function isAllowedToBuyToday(r, pa) {
  if (!r || isRowHold(r)) return false;
  const p = pa || r._pa || evaluatePriceAction(r, getLiveTimeContext());
  const z = p ? p.z : getLiveZones(r);
  if (!z || z.is_prep || !z.is_t1_watch) return false; // T日新信号/预备池今日一律不触发买点！
  if (p.liveFuse || p.state === "T1_HIGH_OPEN" || p.state === "T1_NUKE_SKIP" || p.state === "BELOW_STOP") return false;
  if (r.has_fatal_risk || r.is_loss || (r._annMine && r._annMine.hit) || (r._newsAlert && r._newsAlert.kind === 'black_swan')) return false;
  const shSt = getLiveShBull20();
  const mb = STATE.market_breadth || {};
  if (!shSt.bull20 || Boolean(mb.is_diverge)) return false;
  const mpW = parseToWan(r.lw_mingpan), apW = parseToWan(r.lw_anpan);
  if (!isNaN(mpW) && !isNaN(apW) && mpW > 0 && apW < 0) return false;
  const v17Check = r._v17 || classifyV17Stock(r);
  if (!v17Check.canTrade || !v17Check.lwPass) return false;
  const nowBjA = getBjPartsNow();
  if (getLiveTimeContext().isLive && nowBjA.hm >= (9 * 60 + 30) && nowBjA.hm < (9 * 60 + 45)) return false;
  return isBuyableAction(r);
}

// 机器防卖飞底层判别引擎 2.0：六维量化区分「真换手洗盘」「真出货派发」+「右侧拐头确认低吸（破解-1.5%逆向飞刀陷阱）」
function analyzeIntradayWashout(s, fsData) {
  const prevZt = isPrevLimitUp(s);
  const mpW = parseToWan(s.lw_mingpan), apW = parseToWan(s.lw_anpan);
  const hasLw = !isNaN(mpW) || !isNaN(apW);
  const mp = hasLw ? (isNaN(mpW) ? 0 : mpW) : 0;
  const ap = hasLw ? (isNaN(apW) ? 0 : apW) : 0;
  const tot = mp + ap;
  const lwTrap = hasLw && mp > 0 && ap < 0;
  const lwBothIn = hasLw && mp > 0 && ap > 0;
  const lwHiddenIn = hasLw && ap > 0 && mp <= 0 && (tot >= 0 || ap >= Math.abs(mp) * 0.55);
  const lwState = !hasLw ? "none" : (lwTrap ? "trap" : (lwBothIn ? "both_in" : (lwHiddenIn ? "hidden_in" : (tot < 0 ? "out" : "flat"))));
  const lwCnMap = { both_in: "明暗双入", hidden_in: "明砸暗吸", trap: "⚠️明拉暗砸诱多", out: "净流出", flat: "偏平", none: "未验老王" };

  if (!fsData || !Array.isArray(fsData.prices) || !(fsData.preClose > 0)) {
    return null;
  }
  const preC = Number(fsData.preClose);
  const validBars = [];
  for (let i = 0; i < fsData.prices.length; i++) {
    const p = fsData.prices[i];
    if (p != null && p > 0) {
      validBars.push({
        t: fsData.times[i] || "",
        p: Number(p),
        a: Number((fsData.avgs && fsData.avgs[i]) || p),
        v: Number((fsData.vols && fsData.vols[i]) || 0),
      });
    }
  }
  if (validBars.length < 3) return null;

  const last = validBars[validBars.length - 1];
  let dayHi = 0, dayLo = 999999;
  let bv = 0, sv = 0;
  const nfSeries = [];
  for (let i = 0; i < validBars.length; i++) {
    const b = validBars[i];
    if (b.p >= dayHi) dayHi = b.p;
    if (b.p <= dayLo) dayLo = b.p;
    const prevP = i > 0 ? validBars[i - 1].p : preC;
    const wVol = Math.max(b.v, 1);
    if (b.p > prevP || (b.p === prevP && b.p >= b.a)) bv += wVol;
    else sv += wVol;
    nfSeries.push((bv - sv) / Math.max(bv + sv, 1) * 100.0);
  }

  const netFlowPct = Math.round((nfSeries[nfSeries.length - 1] || 0) * 10) / 10;
  const nfPrev5 = nfSeries.length >= 6 ? nfSeries[nfSeries.length - 6] : netFlowPct;
  const recent15 = validBars.slice(-15);
  const avgVol15 = recent15.reduce((acc, x) => acc + x.v, 0) / Math.max(recent15.length, 1);
  const minPx15 = Math.min(...recent15.map(x => x.p));
  const hasDiv = Boolean(validBars.length >= 15 && last.p <= minPx15 * 1.003 && (netFlowPct - nfPrev5) >= 2.0);

  // [维度5] 分时均价线斜率（对比15分钟前均价）
  const refAvgIdx = Math.max(0, validBars.length - 16);
  const refAvg = validBars[refAvgIdx].a || last.a;
  const vwapSlopePct = refAvg > 0 ? Math.round(((last.a - refAvg) / refAvg * 100.0) * 100) / 100 : 0;
  const vwapSlopeTag = vwapSlopePct >= 0.12 ? "↗上翘" : (vwapSlopePct <= -0.12 ? "↘下压" : "→走平");

  // [维度6] 分时高低点台阶结构（近30分钟前半段 vs 后半段）
  let stepTag = "震荡整理";
  if (validBars.length >= 16) {
    const seg = validBars.slice(-30);
    const mid = Math.floor(seg.length / 2);
    const s1 = seg.slice(0, mid), s2 = seg.slice(mid);
    const lo1 = Math.min(...s1.map(x => x.p)), lo2 = Math.min(...s2.map(x => x.p));
    const hi1 = Math.max(...s1.map(x => x.p)), hi2 = Math.max(...s2.map(x => x.p));
    if (lo2 > lo1 * 1.001 && hi2 >= hi1 * 0.997) stepTag = "底抬高";
    else if (hi2 < hi1 * 0.9985 && lo2 < lo1 * 0.9985) stepTag = "顶底压低";
  }

  // [维度7] 早盘换手进度健康度（防早盘30分钟爆出死亡天量却封不住板）
  const ctxNow = getLiveTimeContext();
  const curHsl = Number(s.hsl || 0);
  const estFullHsl = (ctxNow.isLive && ctxNow.volRatio > 0.05) ? Math.round((curHsl / ctxNow.volRatio) * 10) / 10 : curHsl;
  const isDeadlyHeavyVol = Boolean(prevZt && curHsl >= 8.0 && estFullHsl >= 28.0 && !Boolean(s.is_zt) && dayHi > 0 && ((dayHi - last.p) / dayHi * 100.0) >= 2.2);

  // 统计最近20分钟内的「放量砸盘脉冲」与「跌量/涨量比」
  const recent20 = validBars.slice(-20);
  let dumpSpikes = 0, recUpVol = 0, recDnVol = 0;
  for (let i = 1; i < recent20.length; i++) {
    const cur = recent20[i], prev = recent20[i - 1];
    if (cur.p < prev.p) {
      recDnVol += cur.v;
      const barDrop = (cur.p - prev.p) / Math.max(prev.p, 0.01);
      if (barDrop <= -0.005 && avgVol15 > 0 && cur.v >= avgVol15 * 1.85 && cur.p < cur.a) dumpSpikes++;
    } else if (cur.p > prev.p) {
      recUpVol += cur.v;
    }
  }
  const volRatioDnUp = recUpVol > 0 ? Math.round((recDnVol / recUpVol) * 100) / 100 : (recDnVol > 0 ? 2.0 : 1.0);

  // 连续跌破分时均价线 / 水面线的分钟数（核心时间滤波器）
  let belowVwapMins = 0;
  for (let i = validBars.length - 1; i >= 0; i--) {
    if (validBars[i].p < validBars[i].a * 0.999) belowVwapMins++;
    else break;
  }
  let belowWaterMins = 0;
  for (let i = validBars.length - 1; i >= 0; i--) {
    if (validBars[i].p < preC * 0.9995) belowWaterMins++;
    else break;
  }
  const chgPct = (last.p - preC) / preC * 100.0;
  const dropFromHighPct = dayHi > 0 ? ((dayHi - last.p) / dayHi * 100.0) : 0;
  const isZtNow = Boolean(s.is_zt) || chgPct >= 9.75;
  const aboveWater = last.p >= preC * 0.9995;
  const aboveVwap = last.p >= last.a * 0.999;
  const isEarly20m = validBars.length <= 20;

  // 老王盘中暗盘斜率（对比当日上一次抓取）
  const lwPrevAp = s._lwPrevAp != null ? Number(s._lwPrevAp) : null;
  const lwApDelta = (hasLw && lwPrevAp != null && !isNaN(lwPrevAp)) ? Math.round(ap - lwPrevAp) : null;
  const lwStealthRun = Boolean(lwApDelta != null && lwApDelta <= -300);

  // 六维机器真出货裁决
  const trueDumpByLw = lwTrap || (lwStealthRun && ap < 0);
  const trueDumpByStair = (belowVwapMins >= 8) && (vwapSlopePct <= -0.18) && (stepTag === "顶底压低");
  const trueDumpByVwap = (belowVwapMins >= 12) && (dumpSpikes >= 1 || netFlowPct <= -14 || volRatioDnUp >= 1.75);
  const trueDumpByWater = (!aboveWater && chgPct <= -1.8 && belowWaterMins >= 10 && (dumpSpikes >= 1 || netFlowPct <= -12));
  const isTrueDump = Boolean(!isZtNow && (trueDumpByLw || trueDumpByStair || trueDumpByVwap || trueDumpByWater || isDeadlyHeavyVol));

  // 右侧拐头确认低吸引擎（专治盲目挂 -1.5% 限价单的“逆向选择接飞刀”陷阱！）
  const zLive = getLiveZones(s);
  const dipPx = Number(zLive.dip_px || (preC * 0.985));
  const recent12 = validBars.slice(-12);
  const touchedDipZone = recent12.some(b => b.p <= dipPx * 1.006 && b.p >= zLive.stop_line);
  const last4 = validBars.slice(-4);
  const min4 = Math.min(...last4.map(x => x.p));
  const stoppedFalling3m = last4.length >= 3 && last.p > min4 * 1.001 && last.p >= last4[last4.length - 2].p;
  let dipConfirmHtml = "";
  if (isAllowedToBuyToday(s) && !isZtNow && dipPx > 0) {
    if (last.p < zLive.stop_line || (last.p <= dipPx * 1.004 && (isTrueDump || dumpSpikes >= 1 || vwapSlopePct <= -0.22))) {
      dipConfirmHtml = `<div class="dip-confirm-bar bad">🛑 【防逆向接飞刀】放量砸穿绿买区(${dipPx.toFixed(2)})且均价下压！严禁死挂限价单接飞刀，立刻撤单！</div>`;
    } else if (touchedDipZone && stoppedFalling3m && !lwTrap && dumpSpikes === 0 && volRatioDnUp <= 1.35) {
      dipConfirmHtml = `<div class="dip-confirm-bar ok">🟢 【右侧拐头确认吸】已回踩绿区(${dipPx.toFixed(2)})且连续止跌不再创新低、无放量砸盘！可按卖一价主动低吸（破解排队买不到牛股）！</div>`;
    } else if (last.p <= dipPx * 1.012 && last.p >= zLive.stop_line) {
      dipConfirmHtml = `<div class="dip-confirm-bar wait">⏳ 【贴近绿买区 ${dipPx.toFixed(2)}】别提前盲挂死单！等分时连续3分钟不创新低且缩量拐头时再吃进。</div>`;
    }
  }

  let mode = "wait", cls = "", badge = "⚖️ 盘口观察", title = "分时多空博弈中", advice = "", shieldOn = false;
  if (isZtNow) {
    mode = "strong"; cls = "strong"; badge = "🚀 封板格局"; shieldOn = true;
    title = "已封涨停 · 严禁提前卖飞";
    advice = "盘口封板强势，👑卖10不设上限继续格局；只有炸板且放量跌破分时均价线才考虑兑现。";
  } else if (isTrueDump) {
    mode = "dump"; cls = "dump"; badge = "🚨 确认真出货"; shieldOn = false;
    const reasons = [];
    if (trueDumpByLw) reasons.push(lwTrap ? "老王明拉暗砸诱多" : `暗盘较上次骤降${lwApDelta}万偷跑`);
    if (isDeadlyHeavyVol) reasons.push(`昨涨停早盘预估天量换手(${estFullHsl}%)滞涨回落`);
    if (trueDumpByStair) reasons.push(`均价下压(${vwapSlopePct}%) + 顶底压低破均价${belowVwapMins}分`);
    if (trueDumpByVwap && !trueDumpByStair) reasons.push(`放量破分时均价已达${belowVwapMins}分钟站不回`);
    if (trueDumpByWater) reasons.push(`水下放量砸盘(${chgPct.toFixed(1)}%)且净流${netFlowPct.toFixed(0)}%`);
    title = `机器判定真出货/有效破位（${reasons.join(" + ")}）`;
    advice = "已解除防卖飞护盾！这不是洗盘，反抽均价线无力果断清仓/止盈，绝不幻想再涨停。";
  } else if (prevZt && aboveWater) {
    mode = "shield"; cls = "shield"; badge = "🛡️ 昨涨停防卖飞"; shieldOn = true;
    title = dropFromHighPct >= 1.2
      ? `昨涨停水上真换手（回踩${dropFromHighPct.toFixed(1)}% · 均价${vwapSlopeTag} · ${stepTag}）`
      : `昨涨停水上强势换手（+${chgPct.toFixed(1)}% · 均价${vwapSlopeTag}）`;
    advice = "【V15.7防卖飞护盾】2年数据实锤：昨涨停股过早机械卖半反少赚2.7%！水上缩量换手未破0%水面(" + preC.toFixed(2) + ")且无均价下压/老王诱多时，稳稳按卖10/卖8全仓格局（仅心态求稳或明显放量滞涨时才自愿卖半），绝不被1~10分钟洗盘吓清！";
  } else if (lwHiddenIn || lwBothIn) {
    mode = "shield"; cls = "shield"; badge = "🛡️ 资金托底洗盘"; shieldOn = true;
    title = `${lwCnMap[lwState]} + 均价${vwapSlopeTag}/${stepTag}（倾向真换手洗盘）`;
    advice = aboveVwap
      ? `主力资金${lwCnMap[lwState]}且股价站稳分时均价(${last.a.toFixed(2)})，继续持有；冲高滞涨可卖半留半。`
      : `虽暂在均价下方(${belowVwapMins}分钟)，但老王${lwCnMap[lwState]}且无连续放量砸盘，未破-4.5%防针硬止损前勿被插针吓跑！`;
  } else if (belowVwapMins > 0 && belowVwapMins < 10 && dumpSpikes === 0 && vwapSlopePct > -0.18) {
    mode = "shield"; cls = "shield"; badge = "⚡ 插针时间滤波"; shieldOn = true;
    title = `${isEarly20m ? "早盘20分钟高波动换手" : "短时缩量下探"}（破均价仅${belowVwapMins}分 · 均价${vwapSlopeTag}）`;
    advice = "【时间滤波器生效】1~9分钟缩量下探极易是主力插针洗浮筹！不破-4.5%防针硬止损前，多观察到满12分钟看能否缩量收回均价(" + last.a.toFixed(2) + ")，切忌一秒吓割。";
  } else if (hasDiv || (dropFromHighPct >= 1.2 && volRatioDnUp <= 1.15 && netFlowPct >= -8)) {
    mode = "shield"; cls = "shield"; badge = "🛡️ 缩量良性洗盘"; shieldOn = true;
    title = hasDiv ? "分时出现底背离（价低流升 · 承接出现）" : `缩量回踩（跌/涨量比 ${volRatioDnUp.toFixed(2)} · ${stepTag}）`;
    advice = "回调量能萎缩且抛压有限，属良性换手洗盘；有浮盈可先卖半稳心态，底仓守均价/水面与-4.5%防针止损线。";
  } else if (aboveVwap && aboveWater && netFlowPct >= 6) {
    mode = "strong"; cls = "strong"; badge = "🔥 均线上强势"; shieldOn = true;
    title = `水上站稳分时均价 · 均价${vwapSlopeTag} · ${stepTag}`;
    advice = "分时净流为正且站稳均价线(" + last.a.toFixed(2) + ")，耐心拿住让利润跑；若冲高回落先卖半留半。";
  } else {
    mode = "wait"; cls = ""; badge = "⚖️ 盘口观察"; shieldOn = false;
    title = aboveVwap ? `分时均价上方震荡（均价${vwapSlopeTag}）` : `分时均价下方偏弱（已${belowVwapMins}分 · 均价${vwapSlopeTag}）`;
    advice = aboveVwap
      ? `现价贴近分时均价(${last.a.toFixed(2)})，观察后续放量方向；如未验老王建议点上方「验老王」核实资金真假。`
      : `已压在均价(${last.a.toFixed(2)})下方${belowVwapMins}分钟，若满12分钟仍站不回或放量砸盘，果断减仓防守。`;
  }

  const nfCls = netFlowPct >= 5 ? "g" : (netFlowPct <= -10 ? "r" : "y");
  const vrCls = volRatioDnUp <= 1.15 ? "g" : (volRatioDnUp >= 1.7 ? "r" : "y");
  const slCls = vwapSlopePct >= 0.12 ? "g" : (vwapSlopePct <= -0.12 ? "r" : "y");
  const stCls = stepTag === "底抬高" ? "g" : (stepTag === "顶底压低" ? "r" : "y");
  const vwCls = belowVwapMins === 0 ? "g" : (belowVwapMins >= 12 ? "r" : "y");
  const lwCls = (lwBothIn || lwHiddenIn) ? "g" : (lwTrap || lwState === "out" ? "r" : "y");
  const metricsHtml = `
    <span class="wm-pill">均价斜率 <b class="${slCls}">${vwapSlopeTag}(${vwapSlopePct >= 0 ? "+" : ""}${vwapSlopePct.toFixed(2)}%)</b></span>
    <span class="wm-pill">台阶结构 <b class="${stCls}">${stepTag}</b></span>
    <span class="wm-pill">分时净流 <b class="${nfCls}">${netFlowPct >= 0 ? "+" : ""}${netFlowPct.toFixed(1)}%</b>${hasDiv ? " [底背离]" : ""}</span>
    <span class="wm-pill">跌/涨量比 <b class="${vrCls}">${volRatioDnUp.toFixed(2)}x</b>${dumpSpikes > 0 ? ` · 砸${dumpSpikes}次` : ""}</span>
    <span class="wm-pill">破均价 <b class="${vwCls}">${belowVwapMins}分</b>${isDeadlyHeavyVol ? ` · <b class="r">预估天量${estFullHsl}%</b>` : ""}</span>
    <span class="wm-pill">老王 <b class="${lwCls}">${lwCnMap[lwState]}</b>${lwApDelta != null ? ` (较上次${lwApDelta >= 0 ? "+" : ""}${lwApDelta}万)` : ""}</span>
  `;

  return {
    mode, cls, badge, title, advice, shieldOn, isTrueDump, prevZt, vwapSlopePct, vwapSlopeTag, stepTag, estFullHsl, isDeadlyHeavyVol,
    netFlowPct, volRatioDnUp, belowVwapMins, belowWaterMins, dumpSpikes, hasDiv, dropFromHighPct, preClose: preC, lastAvg: last.a,
    metricsHtml, dipConfirmHtml
  };
}

// 手机券商条件单直抄剧本（把盯盘手抖彻底交给券商服务器执行）
function buildCondOrderScriptHtml(s, h, z) {
  if (!h) return "";
  const stop45 = h.cost * 0.955;
  const bePx = h.effBreakeven ? h.effBreakeven : (h.cost * 1.002);
  const split30 = h.cost * 1.030;
  const tp70 = h.cost * 1.070;
  const lock5 = h.cost * 1.050;
  const preC = Number((s._wash && s._wash.preClose) || s.prev_close || 0);
  const prevZt = isPrevLimitUp(s);
  const holdDays = calcHoldTradeDaysJs(s);
  const useS7 = isV17Sell7();
  const effFloor = h.halfSold ? Math.max(stop45, bePx) : (h.peakPnl >= 6.0 && !useS7 ? lock5 : (h.peakPnl >= 2.5 ? Math.max(bePx, h.cost * 1.002) : stop45));
  const dayBadge = holdDays >= 5
    ? `<b class="b-bad">⏰ 已满 T+${holdDays}/5（今日14:50前未封板清仓）</b>`
    : `<span>📅 持仓第 <b>${holdDays}/5</b> 交易日（对称T+5闭环）</span>`;
  const halfNote = h.halfSold
    ? `✅ <b>已卖半锁定 +${h.halfLockedPct.toFixed(1)}%</b> → 剩余底仓保本线 <b class="b-good">${bePx.toFixed(2)} 元</b>（整笔净盈亏 ${h.totalNetPnl >= 0 ? "+" : ""}${h.totalNetPnl.toFixed(2)}%）`
    : (prevZt
      ? `🚀 <b>昨涨停防卖飞护盾</b>：水上缩量换手不急着+3%卖半！守0%水面(${preC > 0 ? preC.toFixed(2) : "-"})格局，14:30未封再清`
      : (useS7
        ? `🎯 <b>当前满仓（V17.0 卖7·T+5）</b>：冲到 <b class="b-good">${split30.toFixed(2)} 元(+3.0%)</b> 果断先卖 <b>1/2 落袋</b>，余半改保本冲 +7% 或拿满 T+5 清！`
        : `👑 <b>当前满仓（V17.0 卖10·T+5）</b>：冲+2.5%收+0.5%抬保本到 ${bePx.toFixed(2)}，冲+6%挂+5%移动锁利，最晚 T+5 尾盘清！`));
  const cond1 = `① <b>保命止损/保本条件单</b>：跌破 <b class="b-bad">${effFloor.toFixed(2)} 元</b> 全仓市价卖出（${h.halfSold ? "余半保本线" : (h.peakPnl >= 6.0 && !useS7 ? "+5%移动锁利" : (h.peakPnl >= 2.5 ? "保本底线+0.2%" : "-4.5%防针硬止损"))}）`;
  const cond2 = h.halfSold
    ? `② <b>余半止盈条件单</b>：涨到 <b class="b-good">${tp70.toFixed(2)} 元(+7.0%)</b> 全仓止盈；未到则最晚 <b>T+5(第5天)14:50</b> 清仓！`
    : (useS7
      ? `② <b>卖半落袋条件单</b>：涨到 <b class="b-good">${split30.toFixed(2)} 元(+3.0%)</b> 自动卖出 <b>1/2 仓位</b>（卖完立刻把①改挂保本价 ${bePx.toFixed(2)} 元）！`
      : `② <b>移动锁利条件单</b>：涨破 <b class="b-good">${(h.cost * 1.06).toFixed(2)} 元(+6%)</b> 后挂跌破 <b class="b-warn">${lock5.toFixed(2)} 元(+5%)</b> 全仓卖出，或 T+5 尾盘清！`);
  return `
    <div class="cond-script-box">
      <div class="cond-script-hd"><span>📱 V17.0 券商条件单直抄（挂完锁屏去上班）</span>${dayBadge}</div>
      <div>${halfNote}</div>
      <div>${cond1}</div>
      <div>${cond2}</div>
    </div>
  `;
}

function evaluateHoldingAlert(r, pa) {
  const cost = Number(r.hold_cost || 0);
  if (!(cost > 0)) return null;
  const halfSellPx = Number(r.hold_half_sell_px || 0);
  const halfSold = halfSellPx > 0;
  const halfLockedPct = halfSold ? Math.round(((halfSellPx - cost) / cost * 100.0 - 0.20) * 100) / 100 : 0;
  // 剩余 1/2 底仓等效保本价：保证两半合计扣双边0.2%费后不亏钱
  const effBreakeven = halfSold ? Math.round(Math.max(0.01, (2.0 * cost - halfSellPx * 0.998 + cost * 0.002)) * 100) / 100 : null;
  const prevZt = isPrevLimitUp(r);
  const wash = r._wash || null;
  const baseDd = Math.min(Math.max(Number(r.hold_dd_pct || 3.5), 1.0), 15.0);
  const ddLimit = prevZt ? Math.max(baseDd, 5.5) : baseDd;
  const price = Number(r.price || 0);
  const chg = Number(r.change_pct || 0);
  const preC = Number((wash && wash.preClose) || r.prev_close || (price > 0 ? (price / (1 + chg / 100.0)) : 0));
  const peak = Math.max(Number(r.hold_peak || 0), cost, price > 0 ? price : 0);
  const peakPnl = (peak - cost) / cost * 100.0;
  const ddFromPeak = (peak > 0 && price > 0) ? Math.max(0.0, (peak - price) / peak * 100.0) : 0.0;
  const trailPrice = peak * (1.0 - ddLimit / 100.0);
  const stop45 = cost * 0.955;
  const bePx = cost * 1.002;
  const lock5Px = cost * 1.050;
  const mpW = parseToWan(r.lw_mingpan), apW = parseToWan(r.lw_anpan);
  const lwTrap = !isNaN(mpW) && !isNaN(apW) && mpW > 0 && apW < 0;
  const isTrueDump = Boolean(lwTrap || (wash && wash.isTrueDump));
  const nowHm = getBjPartsNow().hm;
  const totalNetPnl = (halfSold && price > 0) ? Math.round((((halfSellPx + price) / (2.0 * cost) - 1.0) * 100.0 - 0.20) * 100) / 100 : null;
  const baseObj = { cost, peak, ddLimit, peakPnl, ddFromPeak, trailPrice, halfSold, halfSellPx, halfLockedPct, effBreakeven, totalNetPnl };

  if (!(price > 0)) {
    return Object.assign(baseObj, { pnl: 0, level: "ok", diagTitle: "⏳ 等待行情同步", diagAdvice: "等待最新实时价格", label: "🛡️ 卖10守护中", tip: "等待行情同步" });
  }
  const pnl = (price - cost) / cost * 100.0;
  const z = (pa && pa.z) ? pa.z : getLiveZones(r);
  const isZt = Boolean(r.is_zt) || chg >= 9.75;

  // 1) V15.7 绝对保命底线：卖10防针硬止损 -4.5% / 提纯排雷红牌【雷/落/破】
  const hardFloorPx = halfSold ? Math.max(stop45, effBreakeven) : stop45;
  if (r.has_fatal_risk || (!halfSold && pnl <= -4.5) || (halfSold && price <= hardFloorPx && pnl < 0)) {
    const lbl = pnl <= -4.5 ? `🔴 触-4.5%止损(${pnl.toFixed(1)}%)` : (r.has_fatal_risk ? "🚨 触发排雷止损" : `🔴 破止损位(${hardFloorPx.toFixed(2)})`);
    const adv = r.has_fatal_risk
      ? `【触发【雷/落/破】逃顶红牌】虽然现价 ${price.toFixed(2)} 还在防针损线(${hardFloorPx.toFixed(2)})上方，但盘面已亮出逃顶红牌，注意冲高兑现！`
      : `【V17卖10硬止损触发】已跌破 -4.5% 防针红线(${hardFloorPx.toFixed(2)})，立刻市价砍仓认错！`;
    return Object.assign(baseObj, { pnl, level: "danger", diagTitle: "🔴 触发硬止损/排雷（立刻认错）", diagAdvice: adv, label: lbl, tip: adv });
  }
  if (isZt) {
    const adv = `已封涨停（总盈 +${pnl.toFixed(1)}%${halfSold ? ` · 已卖半剩半纯利润博弈` : ""}），防卖飞继续格局，盯紧炸板且放量破均价才撤！`;
    return Object.assign(baseObj, { pnl, level: "ok", diagTitle: "🚀 涨停格局（绝不卖飞）", diagAdvice: adv, label: `🚀 涨停格局(+${pnl.toFixed(1)}%)`, tip: adv });
  }
  if (isTrueDump && pnl > 0) {
    const adv = `【确认真出货·立刻兑现】${lwTrap ? "老王明拉暗砸诱多" : "分时微结构确认真派发（均价下压/放量破位）"}！当前尚盈 +${pnl.toFixed(1)}%，立刻落袋不幻想反包！`;
    return Object.assign(baseObj, { pnl, level: "profit", diagTitle: "🚨 真出货确认（立刻落袋）", diagAdvice: adv, label: `🚨 真出货·锁盈(+${pnl.toFixed(1)}%)`, tip: adv });
  }

  // 2) 🚀 昨涨停股专属「防卖飞护盾」（2年数据实锤：不机械+3%卖半，稳拿卖10/卖8吃满大肉！）
  if (prevZt) {
    if (chg >= 0) {
      if (nowHm >= 14 * 60 + 30 && chg < 4.0) {
        const adv = `【昨涨停尾盘14:30未封板】全天水上换手但尾盘未能转强冲板（当前总盈 +${pnl.toFixed(1)}%），按纪律兑现落袋。`;
        return Object.assign(baseObj, { pnl, level: "profit", diagTitle: "🟠 昨涨停尾盘未封·落袋", diagAdvice: adv, label: `🟠 尾盘兑现(+${pnl.toFixed(1)}%)`, tip: adv });
      }
      const isPulling = (wash && wash.dropFromHighPct >= 1.2) || ddFromPeak >= 1.5;
      const halfHint = halfSold
        ? `你已自愿卖半锁住+${halfLockedPct.toFixed(1)}%，剩半等效保本低至${effBreakeven.toFixed(2)}元，安心博二板！`
        : `2年数据证实昨板不急着机械卖半（卖8均益+12.77%高于卖半），稳稳拿住防被水上洗盘吓飞！`;
      const adv = isPulling
        ? `【昨涨停水上真换手·防卖飞护盾】盘中回踩未破0%水面(${preC.toFixed(2)})且无真出货！${halfHint}`
        : `【昨涨停水上强势·防卖飞格局】当前盈 +${pnl.toFixed(1)}%，回撤容忍自动放宽至 ${ddLimit}%！${halfHint}`;
      return Object.assign(baseObj, { pnl, level: "ok", diagTitle: halfSold ? "🛡️ 已卖半·昨板底仓博二板" : "🛡️ 昨涨停水上换手·稳拿防卖飞", diagAdvice: adv, label: `🛡️ 昨板防卖飞(+${pnl.toFixed(1)}%)`, tip: adv });
    } else if (pnl > 0 && !isTrueDump && (!wash || wash.belowWaterMins < 10)) {
      const adv = `【昨涨停水下瞬时洗盘】刚跌破0%水面（仍浮盈 +${pnl.toFixed(1)}%），无放量砸盘与老王明拉暗砸，观察10分钟能否收回水面(${preC.toFixed(2)})，防插针卖飞！`;
      return Object.assign(baseObj, { pnl, level: "ok", diagTitle: "⚡ 昨板瞬破水面·看10分滤波", diagAdvice: adv, label: `⚡ 昨板洗盘(+${pnl.toFixed(1)}%)`, tip: adv });
    }
  }

  // 3) V17.0 对称 T+5 持仓守护（自动适配 🎯卖7·T+5 与 👑卖10·T+5）
  const holdDays = calcHoldTradeDaysJs(r);
  const useS7 = isV17Sell7();
  const split30Px = cost * 1.030, tp70Px = cost * 1.070;

  if (useS7 && (!halfSold) && pnl >= 3.0) {
    const adv = `【🎯 V17.0 卖7·+3%卖半触发】现价已冲破 ${split30Px.toFixed(2)} (+${pnl.toFixed(1)}%)！果断先卖一半落袋，余半保本线抬至 ${bePx.toFixed(2)} 拿满 T+5 冲 +7%！`;
    return Object.assign(baseObj, { pnl, holdDays, level: "profit", diagTitle: "🎯 触+3%卖半线（立刻先卖一半）", diagAdvice: adv, label: `🎯 卖半(+${pnl.toFixed(1)}%)`, tip: adv });
  }
  if (useS7 && halfSold && pnl >= 7.0) {
    const adv = `【🔥 V17.0 卖7·+7%全清触发】余半底仓已冲破 ${tp70Px.toFixed(2)} (+${pnl.toFixed(1)}%)，果断全仓止盈吃满大肉！`;
    return Object.assign(baseObj, { pnl, holdDays, level: "profit", diagTitle: "🔥 触+7%全清线（落袋收官）", diagAdvice: adv, label: `🔥 +7%全清`, tip: adv });
  }
  if (holdDays >= 5 && (!isZt)) {
    const adv = `【⏰ V17.0 满 T+5 闭环】已持满第 ${holdDays} 个交易日且未封涨停（当前 ${pnl >= 0 ? "+" : ""}${pnl.toFixed(1)}%），今日 14:50 前清仓闭环、释放本金！`;
    return Object.assign(baseObj, { pnl, holdDays, level: "profit", diagTitle: `⏰ 满 T+${holdDays}/5 到期（今日清仓）`, diagAdvice: adv, label: `⏰ 满T+5清仓`, tip: adv });
  }
  if ((!useS7) && peakPnl >= 6.0 && pnl <= 5.0) {
    const adv = `【👑 V17.0 卖10·+5%移动锁利触发】最高曾盈 +${peakPnl.toFixed(1)}% 现回落至 +5% 移动线(${lock5Px.toFixed(2)})，果断落袋！`;
    return Object.assign(baseObj, { pnl, holdDays, level: "profit", diagTitle: "🟠 触发+5%移动锁利（落袋）", diagAdvice: adv, label: `🟠 +5%移动锁利`, tip: adv });
  }
  if (peakPnl >= 2.5 && pnl <= 0.2) {
    const adv = `【🛡️ V17.0 保本底线触发】最高曾盈 +${peakPnl.toFixed(1)}% 现回吐至保本位(${bePx.toFixed(2)})，严禁盈利变亏损立刻清仓！`;
    return Object.assign(baseObj, { pnl, holdDays, level: "danger", diagTitle: "🛡️ 触发保本底线（平盘走）", diagAdvice: adv, label: "🛡️ 触保本底线", tip: adv });
  }
  if (peakPnl >= 8.0 && ddFromPeak >= ddLimit) {
    const adv = `较最高 ${peak.toFixed(2)} 已回撤 ${ddFromPeak.toFixed(1)}% 破回撤线 ${trailPrice.toFixed(2)}，立刻锁定 +${pnl.toFixed(1)}% 利润！`;
    return Object.assign(baseObj, { pnl, holdDays, level: "profit", diagTitle: "🟠 高位回撤锁利", diagAdvice: adv, label: `🟠 回撤锁利(+${pnl.toFixed(1)}%)`, tip: adv });
  }
  if (peakPnl >= 6.0) {
    const adv = `浮盈 +${pnl.toFixed(1)}%（第${holdDays}/5天）：${halfSold ? `已卖半，` : ""}继续守 ${useS7 ? `+7%全清(${tp70Px.toFixed(2)})` : `+5%移动锁利(${lock5Px.toFixed(2)})`} 拿满 T+5！`;
    return Object.assign(baseObj, { pnl, holdDays, level: "ok", diagTitle: `🔥 主升持股(第${holdDays}/5天)`, diagAdvice: adv, label: `🔥 持股(${holdDays}/5天)`, tip: adv });
  }
  const washTip = (wash && wash.shieldOn) ? `（${wash.badge}，勿被洗出）` : "";
  const adv = `【V17.0 对称T+5持股·第${holdDays}/5天】当前 ${pnl >= 0 ? "+" : ""}${pnl.toFixed(1)}%${halfSold ? `（已卖半·余半保本${effBreakeven.toFixed(2)}）` : ""}${washTip}，下方死守 -4.5% 防针损(${stop45.toFixed(2)})；没破线不乱割，${useS7 ? `冲 ${split30Px.toFixed(2)}(+3%) 先卖半` : `冲+2.5%抬保本/+6%锁+5%`}，最晚 T+5 尾盘清。`;
  return Object.assign(baseObj, { pnl, holdDays, level: "ok", diagTitle: `🔵 蓝区持股(第${holdDays}/5天)·守-4.5%止损`, diagAdvice: adv, label: `🔵 持${holdDays}/5天 ${pnl >= 0 ? "+" : ""}${pnl.toFixed(1)}%`, tip: adv });
}
function getEffectiveTradeDate() {
  const ctx = getLiveTimeContext();
  if (LIVE_QUOTE_DATE) return LIVE_QUOTE_DATE;
  if (ctx.isLive) return ctx.bjDate;
  return String(STATE.trade_date || STATE.tech_date || "").trim();
}
function isRowStaleTech(r) {
  if (isT1DipWatchRow(r)) return false;
  const td = String((r && r.tech_date) || STATE.tech_date || STATE.trade_date || "").trim();
  return Boolean(LIVE_QUOTE_DATE && td && LIVE_QUOTE_DATE > td);
}
function isRowIntradayBroken(r, ctx) {
  if (isT1DipWatchRow(r)) return false;
  if (!ctx || !ctx.isLive || ctx.timePhase === "CALL_AUCTION" || isRowStaleTech(r)) return false;
  const tc = Number(r.tech_close || 0), p = Number(r.price || 0);
  if (!(tc > 0) || !(p > 0)) return false;
  const pt = normalizePoolTypeJs(r.pool_type);
  if (pt === "DRAGON" && p < tc * (r.is_quasi_dragon ? 0.982 : 0.992)) return true;
  if (["KW_RES", "BOX_BREAK"].includes(pt) && (p - tc) / tc <= -0.045) return true;
  return false;
}
function getLwCache() {
  const td = getEffectiveTradeDate();
  try {
    const obj = JSON.parse(localStorage.getItem(LW_CACHE_KEY) || "null");
    if (!obj || typeof obj !== "object") return {};
    if (td && obj.date && obj.date < td) { localStorage.removeItem(LW_CACHE_KEY); return {}; }
    return (obj.map && typeof obj.map === "object") ? obj.map : {};
  } catch (_) { return {}; }
}
function saveLwCache(mapObj) { try { localStorage.setItem(LW_CACHE_KEY, JSON.stringify({ date: getEffectiveTradeDate(), map: mapObj || {} })); } catch (_) {} }
function parseToWan(str) {
  if (str === null || str === undefined) return NaN;
  const s = String(str).trim().replace(/,/g, "");
  if (!s) return NaN;
  const n = parseFloat(s.replace(/[万亿元]/g, ""));
  return isNaN(n) ? NaN : (s.includes("亿") ? n * 10000 : n);
}
function fmtWanOrYi(valOrStr) {
  if (valOrStr === null || valOrStr === undefined || String(valOrStr).trim() === "") return `<span style="color:#94a3b8;">-</span>`;
  const s = String(valOrStr).trim();
  const n = parseToWan(s);
  if (isNaN(n)) return `<span>${esc(s)}</span>`;
  const cls = n > 0 ? "up" : (n < 0 ? "down" : "");
  const sign = n > 0 ? "+" : (n < 0 ? "-" : "");
  const absW = Math.abs(n);
  return `<span class="${cls}">${absW >= 10000 ? `${sign}${(absW / 10000).toFixed(2)}亿` : `${sign}${absW.toFixed(2)}万`}</span>`;
}
function fmtSigned(v, suffix="") {
  if (v === null || v === undefined || isNaN(Number(v))) return "-";
  const n = Number(v);
  return `${n >= 0 ? "+" : ""}${n.toFixed(2)}${suffix}`;
}
function calcFinalRankScoreJs(r, hubFactor) {
  const pt = normalizePoolTypeJs(r.pool_type);
  if (pt === "COIL_PREP") return 0;
  const base = getEffectiveTechBaseJs(r);
  const mpW = parseToWan(r.lw_mingpan), apW = parseToWan(r.lw_anpan);
  const hubDelta = (hubFactor && typeof hubFactor.delta === "number") ? hubFactor.delta : 0;
  if (isNaN(mpW) && isNaN(apW)) return Math.max(0, Math.min(100, Math.round(base + hubDelta)));
  const mp = isNaN(mpW) ? 0 : mpW, ap = isNaN(apW) ? 0 : apW, tot = mp + ap;
  const rawAmt = Number(r.raw_amt_wan || r.amt_wan || 0);
  const hasAmt = rawAmt > 0, amt = Math.max(rawAmt, 1.0);
  const apPct = hasAmt ? (ap / amt * 100.0) : 0.0;
  const totPct = hasAmt ? (tot / amt * 100.0) : 0.0;
  let lwScore = 0.0;
  if (pt === "LOW_QI" || pt === "DI_TO_QI" || pt === "BOX_BREAK") {
    if (mp > 0 && ap < 0) lwScore = -22.0;
    else if (mp > 0 && ap > 0) lwScore = 18.0 + (hasAmt ? Math.min(totPct * 3.0, 17.0) : Math.min(tot / 180.0, 17.0));
    else if (ap > 0 && mp <= 0) lwScore = (tot >= 0 || ap >= Math.abs(mp) * 0.55) ? (14.0 + (hasAmt ? Math.min(apPct * 2.8, 16.0) : Math.min(ap / 200.0, 16.0))) : 2.0;
    else lwScore = (hasAmt && Math.abs(totPct) >= 1.5) ? -14.0 : 4.0;
  } else if (pt === "DRAGON") {
    if (mp > 0 && ap < 0) lwScore = -25.0;
    else if (mp > 0 && ap > 0) lwScore = (!hasAmt || totPct >= 1.2) ? (16.0 + (hasAmt ? Math.min(totPct * 3.0, 19.0) : Math.min(tot / 200.0, 19.0))) : 4.0;
    else if (ap > 0 && mp <= 0) lwScore = ((tot >= 0 || ap >= Math.abs(mp) * 0.70) && (!hasAmt || apPct >= 1.2)) ? (14.0 + (hasAmt ? Math.min(apPct * 2.5, 18.0) : Math.min(ap / 200.0, 18.0))) : -12.0;
    else lwScore = -20.0;
  } else {
    if (mp > 0 && ap > 0) lwScore = (hasAmt && totPct < 1.2) ? Math.min(totPct * 4.0, 5.0) : (15.0 + (hasAmt ? Math.min(totPct * 3.0, 20.0) : Math.min(tot / 200.0, 20.0)));
    else if (ap > 0 && mp <= 0) {
      if (hasAmt && apPct < 1.2) lwScore = Math.min(apPct * 3.0, 4.0);
      else if (tot >= 0) lwScore = 12.0 + (hasAmt ? Math.min(apPct * 2.5, 18.0) : Math.min(ap / 200.0, 18.0));
      else if (ap >= Math.abs(mp) * 0.65) lwScore = Math.min(4.0 + (hasAmt ? apPct * 1.2 : ap / 400.0), 12.0);
      else lwScore = -10.0;
    } else if (mp > 0 && ap < 0) lwScore = -20.0;
    else lwScore = -15.0;
  }
  return Math.max(0, Math.min(100, Math.round(base + lwScore + hubDelta)));
}
// V14.0 双梯队终审裁决引擎（大盘20日线总闸 + 一梯队箱体/缺口 + 二梯队老王真金龙头/共振）
function combineV98AndLaowang(r, ctx, pa, hubMacro, hubFactor) {
  const pt = normalizePoolTypeJs(r.pool_type);
  const isHold = Number(r.hold_cost || 0) > 0;
  const isSmart = isRowSmart(r);
  const isManual = isRowManualOnly(r) || isSmart || isHold;
  const keepPfx = isHold ? "💼 持仓守护" : (isSmart ? "🩺 智选保留" : "📌 自选保留");
  const reject = (tAuto, tManual, reason) => isManual ? [`${keepPfx}·${tManual}`, `持仓/自选不自动踢｜${reason}`, true, 0] : [`❌ 踢出·${tAuto}`, reason, false, 0];
  if (isRowStaleTech(r)) return isManual ? [`${keepPfx}·昨日图待重算`, "新交易日请点「☁️ 云端重算」更新四图与四色区间", true, 0] : ["⏳ 昨日图过期·待重算", "新交易日严禁按昨日图下单，请点「☁️ 云端重算」", true, 0];
  if (isRowIntradayBroken(r, ctx)) return isManual ? [`${keepPfx}·盘中大回撤`, "现价较重算价大幅回落，请点「☁️ 云端重算」复核", true, 0] : ["⚠️ 盘中走坏·待重算", "现价大幅回落，禁止沿用旧买点，请点「☁️ 云端重算」", true, 0];
  if (r.has_fatal_risk) return isManual ? [`${keepPfx}·风控预警`, "触发破/炸/雷/落/阴/撤或核按，立刻看红色止损线", true, 0] : ["❌ 踢出·风控排雷", "触发硬排雷，无条件淘汰", false, 0];
  if (pa && pa.liveFuse) return isManual ? [`${keepPfx}·实时熔断`, `15秒实时风控触发｜${pa.fuseReason}`, true, 0] : ["🚨 实时熔断·禁买", pa.fuseReason || "15秒实时风控熔断，严禁开仓", true, 0];
  if (ctx.timePhase === "CALL_AUCTION") return ["🔔 9:25集合竞价·看竞价板", "竞价期看顶部竞价面板防核按，V14铁律严禁竞价追高", true, 0];
  const timePhase = ctx.timePhase, volRatio = ctx.volRatio, vwapHold = (r.vwap_hold !== false);
  const rawAmt = Number(r.raw_amt_wan || r.amt_wan || 0), hasAmt = rawAmt > 0, amt = Math.max(rawAmt, 1.0);
  const mpW = parseToWan(r.lw_mingpan), apW = parseToWan(r.lw_anpan);
  const hasLw = !isNaN(mpW) || !isNaN(apW);
  const lwAge = (hasLw && r.lw_ts) ? calcTradingMinsJs(r.lw_ts) : null;
  const lwExpired = Boolean(hasLw && lwAge !== null && (lwAge >= 9999 || (ctx.isLive && lwAge >= LW_EXPIRE_MINS)));
  const lwWarn = Boolean(hasLw && !lwExpired && lwAge !== null && ctx.isLive && lwAge >= LW_WARN_MINS);
  r._lwAge = lwAge; r._lwExp = lwExpired; r._lwWarn = lwWarn;
  if (lwExpired) {
    const expTxt = lwAge >= 9999 ? "跨日过期" : `超${lwAge}分过期`;
    return [`⏳ 老王${expTxt}·待复验`, `老王暗盘${expTxt}，点去老王复验`, true, 0];
  }
  const mp = hasLw ? (isNaN(mpW) ? 0 : mpW) : 0, ap = hasLw ? (isNaN(apW) ? 0 : apW) : 0, tot = mp + ap;
  const rScale = Math.max(Math.min(volRatio, 1.0), 0.25);
  const wanGate = Math.max(100.0, 250.0 * rScale);
  const apPct = hasAmt ? (ap / amt * 100.0) : 0.0, totPct = hasAmt ? (tot / amt * 100.0) : 0.0;
  let lwRes = false, lwXi = false, lwWeakNoise = false;
  if (hasAmt) {
    lwRes = hasLw && mp > 0 && ap > 0 && tot >= wanGate && totPct >= 1.2;
    lwXi = hasLw && ap > 0 && mp <= 0 && ap >= wanGate && ap >= Math.abs(mp) * 0.65 && apPct >= 1.2;
    lwWeakNoise = hasLw && ap > 0 && !lwRes && !lwXi;
  } else {
    lwRes = hasLw && mp > 0 && ap > 0 && tot >= wanGate;
    lwXi = hasLw && ap > 0 && mp <= 0 && ap >= wanGate && ap >= Math.abs(mp) * 0.60;
    lwWeakNoise = hasLw && ap > 0 && !lwRes && !lwXi;
  }
  const lwTrap = hasLw && mp > 0 && ap < 0;
  r._lwStrong = Boolean(lwRes || lwXi);
  const validPools = ["LOW_QI", "DI_TO_QI", "KW_RES", "BOX_BREAK", "DRAGON", "COIL_PREP"];
  if (!validPools.includes(pt)) {
    const tip = r.blocked_reason || "非V14双梯队主力形态（已证伪形态停用）";
    if (isManual) return [`${keepPfx}·区间体检`, `持仓/自选不自动踢｜${tip}`, true, 0];
    return ["❌ 踢出·非双梯队", tip, false, 0];
  }
  // 独立蓄势预备池（COIL_PREP）：严禁混入可买与精选，跌破箱底自动淘汰
  if (pt === "COIL_PREP") {
    const zPrep = pa ? pa.z : getLiveZones(r);
    if (r.is_loss || (pa && pa.state === "BELOW_STOP") || (r._annMine && r._annMine.hit)) {
      return reject("破箱底/排雷淘汰", "破箱底预警", `预备池跌破箱底(${zPrep.box_floor.toFixed(2)})或触雷，淘汰出池`);
    }
    const shStP = getLiveShBull20();
    const mbP = STATE.market_breadth || {};
    const lightOk = shStP.bull20 && !mbP.is_diverge && !isEffectiveFreezeJs(mbP) && (lwRes || lwXi) && (hubFactor && hubFactor.secStatus === "top");
    const extraTip = lightOk ? "｜✨满足暖盘+老王+主线特例(最多≤5%观察仓)" : "｜严禁在底部做小T";
    const trigTip = (pa && pa.state === "PREP_IGNITE")
      ? `🔭 预备池·触点火价(${zPrep.trigger_price.toFixed(2)})`
      : `🔭 蓄势待点火(≥${zPrep.trigger_price.toFixed(2)})`;
    return [trigTip, `单列观察·不进精选｜放量破箱顶${zPrep.trigger_price.toFixed(2)}自动晋升箱体倍阳，破箱底${zPrep.box_floor.toFixed(2)}淘汰${extraTip}${(hubFactor && hubFactor.desc) ? "｜" + hubFactor.desc : ""}`, true, 0];
  }
  const techSc = Number(r.focus_score || 0);
  if (!isManual && techSc < V14_MIN_TECH_SCORE) {
    return reject("技分不足54", "技术分偏低", `V14硬闸：技术分 ${techSc} < 54分（2年大数据全线负期望），直接淘汰`);
  }
  const shSt = getLiveShBull20();
  const mb = STATE.market_breadth || {};
  const breadthFreeze = isEffectiveFreezeJs(mb);
  const breadthDiverge = Boolean(mb.is_diverge);
  const hubRetreat = Boolean(hubMacro && hubMacro.retreat);
  const highBomb = Boolean(hubMacro && hubMacro.highBomb);
  const lowHeight = Boolean(hubMacro && hubMacro.lowHeight);
  const hubNote = (hubFactor && hubFactor.desc) ? `｜${hubFactor.desc}` : "";
  const lwWarnNote = lwWarn ? `｜⚠️老王已过${lwAge}分建议复验` : "";
  const z = pa ? pa.z : getLiveZones(r);
  if (!isManual && !shSt.bull20) {
    return ["🚫 大盘破20线·锁死绿买区", `V14第一总闸：上证跌破20日线(${shSt.ma20 || "-"})均亏-0.78%，强制空仓禁买`, true, 0];
  }
  if (!isManual && breadthDiverge) {
    return ["🚫 分化绞肉机·锁死绿买区", `V14总闸：全主板分化市(涨${mb.up_ratio}%·均亏-0.62%)禁开新仓，空仓等暖盘`, true, 0];
  }
  const finalScore = calcFinalRankScoreJs(r, hubFactor);
  const minTotReq = Number(r.min_total_score || POOL_MIN_TOTAL_SCORE[pt] || 60);
  const scoreTag = `｜总分${finalScore}/线${minTotReq}`;
  const lossWarn = r.is_loss ? "｜[亏股禁精选]" : "";
  const scisSt = getMarketScissorState();
  const capPos = (p) => {
    let pOut = p;
    if (hubRetreat || highBomb || breadthFreeze || scisSt.active) pOut = Math.max(5, Math.floor((pOut * 0.5) / 5) * 5);
    return pOut;
  };
  // V15.7 一梯队主力：四大王牌(低灯启/底→启/提纯突·吸) + 箱体倍阳（全享 T+1 温和低吸守护免误删）
  if (V156_ELITE_POOLS.includes(pt)) {
    const t1Name = pt === "LOW_QI" ? "👑 低灯启" : (pt === "DI_TO_QI" ? "🔥 底→启" : (pt === "KW_RES" ? `⚡ 提纯[${r.hit_word || "共振"}]` : "📦 箱体倍阳"));
    const t1Mode = isT1DipWatchRow(r);
    const p = capPos((pt === "LOW_QI" || pt === "DI_TO_QI" || pt === "KW_RES") ? 25 : (pt === "BOX_BREAK" ? 20 : 15));
    // 【体系B · T+1 今日可买】彻底与 T0 选美打分隔离：锁定昨日战力，早盘水下洗盘微负绝不判错杀！
    if (t1Mode) {
      if (lwTrap) return reject("今日诱多出货", "防今日明拉暗砸", "今日盘中老王出现明拉暗砸诱多，立刻放弃！");
      const sigC = Number(z.sig_close || r.signal_close || r.tech_close || r.price || 0);
      const openP = Number(r.day_open || r.price || 0);
      const t1OpenPct = (openP > 0 && sigC > 0) ? ((openP - sigC) / sigC * 100.0) : Number(r.change_pct || 0);
      const frozenSc = getT1FrozenScoreJs(r);
      if (pa && pa.state === "T1_NUKE_SKIP") {
        return [`🛑 ${t1Name}·低开<-3%放弃`, `[T+1买点灯] 今日低开${t1OpenPct.toFixed(1)}%破红线，放弃防接飞刀`, true, 0];
      }
      if (pa && pa.state === "T1_HIGH_OPEN") {
        return [`🛑 ${t1Name}·高开>+1%放弃`, `[T+1买点灯] 今日高开+${t1OpenPct.toFixed(1)}%>+1%（回测砸回大亏），今日放弃`, true, 0];
      }
      if (pa && pa.state === "T1_DIP_HIT") {
        return [`🟢 ${t1Name}·黄金低吸触发(${p}%)`, `[T+1买点灯·昨${frozenSc}分] 已落入黄金窗并踩进-1.5%绿买区(${z.dip_px.toFixed(2)})！缩量3分钟不再创新低即可吃卖一${hubNote}`, true, p];
      }
      if (t1OpenPct <= 0) {
        return [`🟢 ${t1Name}·黄金低开窗(${p}%)`, `[T+1买点灯·昨${frozenSc}分] 今日温和低开(${t1OpenPct.toFixed(1)}%)正是打折买点(非走坏)！看分时企稳可直接吸或等踩${z.dip_px.toFixed(2)}${hubNote}`, true, p];
      }
      return [`🎯 ${t1Name}·平微红等回绿(${p}%)`, `[T+1买点灯·昨${frozenSc}分] 今日开在+${t1OpenPct.toFixed(1)}%黄金窗内，等回绿吸(${z.dip_px.toFixed(2)})，怕踏空可轻仓先上${hubNote}`, true, p];
    }
    // 【体系A · T0 今日新选】精中选精：老王验资后 < 75分 或 诱多/大额流出 直接下沉过期待清
    if (lwTrap) return reject("王牌诱多", "防明拉暗砸", "形态达标但老王明拉暗砸出货，严防次日闷杀");
    if (hasLw && tot < 0 && hasAmt && Math.abs(totPct) >= 1.8) return reject("王牌大额出逃", "主力出逃", `老王净流出达${totPct.toFixed(1)}%，暂弃`);
    if (hasLw && finalScore < ELITE_MIN_VERIFIED_SCORE) return reject("未达75分精选线", "未达75分", `验资后总分${finalScore}低于精中选精75分红线`);
    const lwTag = lwRes ? "老王明暗双入" : (lwXi ? "老王暗盘承接" : (hasLw ? "资金平稳" : "待点⚡验老王"));
    return [`🏆 ${t1Name}·明早T+1低吸(${p}%)`, `[V17.2铁律·今日不追尾盘] ${lwTag}${scoreTag}｜2年实测尾盘买胜率暴跌，明早自动进入【🎯今日可买T+1】09:45后踩${z.dip_px.toFixed(2)}低吸${hubNote}${lossWarn}${lwWarnNote}`, true, p];
  }
  // 二梯队：低位龙头 / 关键词共振（必须经老王明暗双入或真暗吸终审）
  const tag = r.hit_word || ENGINE_CN[pt] || pt;
  if (!hasLw) return [`⏳ 待老王验资·${tag}`, `二梯队${ENGINE_CN[pt]}技分${techSc}过线，须经老王真金终审后放行${hubNote}`, true, 0];
  if (lwTrap) return reject("诱多出货", "防诱多", "老王明拉暗砸出货，严禁接盘");
  if (finalScore < minTotReq) return reject("分低淘汰", "综合分不足", `总分${finalScore}低于${minTotReq}分`);
  if (pt === "DRAGON") {
    if (lwRes || (lwXi && !r.is_quasi_dragon)) {
      let p = capPos(r.is_quasi_dragon ? 10 : 15);
      if (lowHeight) p = 5;
      const mode = lwRes ? "明暗双入" : "真暗盘承接";
      return [`🚀 二梯队龙头·绿区跟(${p}%)`, `[V15.7二梯队] 老王${mode}${scoreTag}｜严禁竞价高开追，等回踩绿区(${z.dip_px.toFixed(2)})承接轻跟，👑卖10止盈${hubNote}${lossWarn}${lwWarnNote}`, true, p];
    }
    return reject("龙资不足", "龙头资金弱", `二梯队龙头须老王真金确认(明${Math.round(mp)}/暗${Math.round(ap)}万)`);
  }
  if ((timePhase === "INTRADAY" || timePhase === "TAIL_CONFIRM") && !vwapHold) {
    return reject("破分时均价", "破均价", "实时跌破分时均价，暂不买进");
  }
  if (lwRes || lwXi) {
    const p = capPos(lwRes ? 15 : 10);
    const mode = lwRes ? "明暗双入" : "真明砸暗吸";
    if (pa && pa.blockChase) {
      return [`🟠 二梯队共振·偏高待踩(${z.dip_px.toFixed(2)})`, `老王${mode}${scoreTag}｜今日拉急勿追，等次日回踩-1.5%绿买区(${z.dip_px.toFixed(2)})低吸${hubNote}`, true, 0];
    }
    return [`✅ 二梯队共振·绿区吸(${p}%)`, `[V15.7二梯队] 共振[${tag}]+老王${mode}${scoreTag}｜次日回踩-1.5%(${z.dip_px.toFixed(2)})右侧拐头吃卖一，👑卖10移动止盈${hubNote}${lossWarn}${lwWarnNote}`, true, p];
  }
  return reject("资金背离", "资金背离", "二梯队共振未过老王真金门槛，淘汰");
}
// === V14.0 第二段结束，紧接着下面粘贴第三段 ===
function hasEngine(r, engKey) {
  const pt = normalizePoolTypeJs(r.pool_type);
  const arr = Array.isArray(r.matched_engines) ? r.matched_engines : [];
  if (engKey === "KW") return pt === "KW_RES" || arr.includes("KW_RES");
  return pt === engKey || arr.includes(engKey);
}
function isTier1Pool(pt) { return V156_ELITE_POOLS.includes(pt); }
function isDragonAction(r) { return (r.signal || "").includes("🚀"); }
function isBuyableAction(r) {
  if (normalizePoolTypeJs(r && r.pool_type) === "COIL_PREP") return false;
  const s = r.signal || "";
  if (s.includes("🔭") || s.includes("🚫") || s.includes("🟡") || s.includes("🟠") || s.includes("⏳") || s.includes("❌") || s.includes("⚠️") || s.includes("🚨") || s.includes("🛑") || s.includes("📌") || s.includes("💼") || s.includes("🩺")) return false;
  return s.includes("🏆") || s.includes("🎯") || s.includes("🔥") || s.includes("✅") || s.includes("⚡") || s.includes("🚀");
}
function isRowBuy(r) { return isBuyableAction(r); }
function isRowKick(r) { return (r.signal || "").includes("❌"); }
function isRowWait(r) { return !isRowBuy(r) && !isRowKick(r); }
function isRowFocus(r) { return (r.buy_rank >= 1 && r.buy_rank <= 4) || (r.dragon_rank >= 1 && r.dragon_rank <= 2); }
function isRowHold(r) { return Number(r.hold_cost || 0) > 0; }
function tierGroupJs(r) {
  if (isRowBuy(r)) return isTier1Pool(normalizePoolTypeJs(r.pool_type)) ? 7 : 6;
  if ((r.signal || "").includes("🟠")) return 5;
  if ((r.signal || "").includes("📌") || (r.signal || "").includes("💼") || (r.signal || "").includes("🩺")) return 2;
  if (isRowWait(r)) return 3;
  return 1;
}
function recomputeAndSortAll() {
  const ctx = getLiveTimeContext();
  STATE.time_phase = ctx.timePhase;
  STATE.vol_ratio = ctx.volRatio;
  const hub = getActiveHub();
  const hubMacro = evaluateHubMacroState(hub);
  const rows = STATE.rows || [];
  let anyStale = false;
  const indCntMap = {};
  rows.forEach(r => {
    const ind = String(r.real_industry || "").trim();
    if (isValidIndustryName(ind) && normalizePoolTypeJs(r.pool_type) !== "COIL_PREP" && !r.has_fatal_risk && getEffectiveTechBaseJs(r) >= V14_MIN_TECH_SCORE) {
      indCntMap[ind] = (indCntMap[ind] || 0) + 1;
    }
  });
  rows.forEach(r => {
    r.pool_type = normalizePoolTypeJs(r.pool_type);
    if (isRowStaleTech(r)) anyStale = true;
    const pa = evaluatePriceAction(r, ctx);
    const hf = evaluateHubFactor(r, hub);
    const ind = String(r.real_industry || "").trim();
    if (isValidIndustryName(ind) && r.pool_type !== "COIL_PREP" && (indCntMap[ind] || 0) >= 2 && hf.secStatus !== "bot") {
      hf.clusterCnt = indCntMap[ind];
      if (hf.secStatus !== "top") {
        hf.delta += 5;
        hf.badges.push({ cls: "wind", txt: `🔥板块抱团(${indCntMap[ind]})+5` });
        hf.desc = (hf.desc ? hf.desc + "；" : "") + `同板块【${ind}】${indCntMap[ind]}只抱团共振(+5分)`;
      } else {
        hf.badges.push({ cls: "wind", txt: `🔥抱团×${indCntMap[ind]}` });
      }
    }
    if (pa.weakMomentum) {
      hf.badges.push({ cls: "hot-over", txt: "⚠️弱动量" });
    }
    r._pa = pa;
    r._hub = hf;
    const [sig, tip, keep, finalPos] = combineV98AndLaowang(r, ctx, pa, hubMacro, hf);
    r.signal = sig; r.signal_tip = tip; r.lw_keep = keep; r.final_pos = finalPos;
    r.rank_score = calcFinalRankScoreJs(r, hf);
    r.buy_rank = 0; r.dragon_rank = 0;
    r._hold = evaluateHoldingAlert(r, pa);
  });
  rows.forEach(r => {
    r.hw_rank = 0;
    const hwEv = evalHighWinEligibilityJs(r);
    r._hwPass = hwEv.ok;
    r._hwReason = hwEv.reason;
  });
  const sortScore = (x) => {
    const weakPen = (x._pa && x._pa.weakMomentum) ? -10 : 0;
    const hwBonus = (HIGH_WIN_MODE && x._hwPass && !isRowHold(x)) ? 50 : 0;
    return getStockTieBreakerScoreJs(x) + hwBonus + weakPen;
  };
  rows.sort((a, b) => {
    const ta = tierGroupJs(a), tb = tierGroupJs(b);
    if (tb !== ta) return tb - ta;
    const sa = sortScore(a), sb = sortScore(b);
    if (sb !== sa) return sb - sa;
    return Number(b.focus_score || 0) - Number(a.focus_score || 0);
  });
  let hwRk = 1;
  rows.forEach(r => {
    if (!isRowHold(r) && r._hwPass && isBuyableAction(r) && !isRowStaleTech(r) && !isRowIntradayBroken(r, ctx)) {
      if (hwRk <= 2) r.hw_rank = hwRk++;
    }
  });
  const shSt = getLiveShBull20();
  const mb = STATE.market_breadth || {};
  let bRank = 1, dRank = 1;
  rows.forEach(r => {
    const pt = r.pool_type;
    const hasLw = (r.lw_mingpan != null && String(r.lw_mingpan).trim() !== "") || (r.lw_anpan != null && String(r.lw_anpan).trim() !== "");
    const isSlowT1 = (!isTier1Pool(pt) && pt !== "DRAGON" && Number(r.hsl || 0) > 0 && Number(r.hsl || 0) < 1.2);
    const hasAnnMine = Boolean(r._annMine && r._annMine.hit);
    const techGateOk = Number(r.focus_score || 0) >= V14_MIN_TECH_SCORE;
    const momGateOk = !(r._pa && r._pa.weakMomentum);
    const envGateOk = shSt.bull20 && !Boolean(mb.is_diverge);
    const scoreFloor = (isTier1Pool(pt) && !hasLw) ? 54 : FEATURED_MIN_SCORE;
    const v156Ok = (!r.v156_score) || Number(r.v156_score) >= 66;
    const featOk = isBuyableAction(r) && envGateOk && techGateOk && momGateOk && !isSlowT1 && !hasAnnMine && v156Ok
      && (Number(r.rank_score || 0) >= scoreFloor) && (!r.is_loss) && (!r._lwExp)
      && (!isRowStaleTech(r)) && (!isRowIntradayBroken(r, ctx)) && !(r._hub && r._hub.hotStatus === "nuke");
    if (!featOk) return;
    if (pt === "DRAGON") { if (dRank <= 2) r.dragon_rank = dRank++; }
    else if (bRank <= 3) { r.buy_rank = bRank++; }
  });
  if (anyStale && !STALE_WARNED) {
    STALE_WARNED = true;
    showStatus(`⚠️ 检测到已跨入新交易日（${LIVE_QUOTE_DATE}），当前四图仍为 ${STATE.tech_date || "昨日"} 数据，已自动隔离防误买。请点顶部「☁️ 四图 · 点我重算」！`, "warn");
  }
  if (!USER_CHOSE_TAB) {
    const hmN = getBjPartsNow().hm;
    if (rows.some(isRowT1Buy) && hmN < 14 * 60 + 25) VIEW_TAB = "t1_buy";
    else if (rows.some(isRowT0New)) VIEW_TAB = "t0_new";
    else if (rows.some(isRowT1Buy)) VIEW_TAB = "t1_buy";
    else if (rows.some(isRowHold)) VIEW_TAB = "hold";
    else VIEW_TAB = "manual_smart";
  }
}
// 已按用户要求彻底关闭自动删除：验资未通过/风控拦截的股票保留在「⚠️ 淘汰待删」与「全部」池中，全部由用户手动删除！
async function autoPruneKickedAutoRows() {
  return 0;
}
function mergeCachedLaowangIntoState() {
  const cache = getLwCache(), holdCache = getHoldCache(), indCache = getIndCache(), annCache = getAnnCache(), localCalcCache = getLocalCalcCache(), rows = STATE.rows || [];
  const hub = getActiveHub();
  if (hub) { STATE.lw_hub = hub; saveHubCache(hub); }
  const nowMs = Date.now();
  let hasLwCnt = 0, cacheChanged = false, holdChanged = false;
  rows.forEach(r => {
    const code = String(r.code).trim();
    if (!r.real_industry && indCache[code] && indCache[code].ind && (nowMs - Number(indCache[code].ts || 0)) < IND_TTL_MS) {
      r.real_industry = indCache[code].ind;
    }
    if (annCache[code] && (nowMs - Number(annCache[code].ts || 0)) < ANN_TTL_MS) {
      r._annMine = annCache[code].val;
    }
    const lc = localCalcCache[code];
    if (lc && lc.need_calc === false && (nowMs - Number(lc._saved_ms || 0)) < 5 * 86400 * 1000) {
      const rPend = isStockPendingCalc(r) || Number(r.focus_score || 0) === 0;
      const lcNewer = Boolean(lc.tech_date && (!r.tech_date || String(lc.tech_date) > String(r.tech_date)));
      if (rPend || lcNewer) {
        const keepCloudSig = (!rPend && !lcNewer && normalizePoolTypeJs(r.pool_type) !== "DIAG");
        r.tech_date = lc.tech_date || r.tech_date;
        r.tech_ts = lc.tech_ts || r.tech_ts;
        if (lc.tech_close != null) r.tech_close = lc.tech_close;
        if (lc.lights != null) r.lights = lc.lights;
        if (rPend || r.scr == null) r.scr = lc.scr;
        if (rPend || r.winner == null) r.winner = lc.winner;
        if (rPend || r.bot_support == null) r.bot_support = lc.bot_support;
        if (rPend || r.box_amp20 == null) r.box_amp20 = lc.box_amp20;
        if (rPend || r.gain60 == null) r.gain60 = lc.gain60;
        if (rPend || r.pos_250 == null) r.pos_250 = lc.pos_250;
        if (lc.c1_cmd) r.c1_cmd = lc.c1_cmd;
        if (lc.c2_top) { r.c2_top = lc.c2_top; r.c2_bot = lc.c2_bot; }
        if (lc.c3_top) { r.c3_top = lc.c3_top; r.c3_bot = lc.c3_bot; }
        if (lc.c4_top) { r.c4_top = lc.c4_top; r.c4_bot = lc.c4_bot; }
        if (!keepCloudSig) {
          if (lc.zones) r.zones = Object.assign({}, r.zones || {}, lc.zones);
          if (lc.hit_summary) r.hit_summary = lc.hit_summary;
          if (lc.v98_tag) r.v98_tag = lc.v98_tag;
          if (Array.isArray(lc.bad_red_tags) && lc.bad_red_tags.length) r.bad_red_tags = lc.bad_red_tags;
          if (Array.isArray(lc.bad_red_reasons) && lc.bad_red_reasons.length) r.bad_red_reasons = lc.bad_red_reasons;
          if (lc.has_fatal_risk) r.has_fatal_risk = true;
        }
        if (lc.health_score != null) r.health_score = lc.health_score;
        if (rPend || Number(r.focus_score || 0) === 0) r.focus_score = lc.focus_score || lc.health_score || 0;
        r.need_calc = false;
      }
    }
    const hasRowLw = (r.lw_mingpan != null && String(r.lw_mingpan).trim() !== "") || (r.lw_anpan != null && String(r.lw_anpan).trim() !== "");
    const cObj = cache[code];
    if (hasRowLw) {
      const rowTs = r.lw_ts || (cObj && cObj.ts) || "";
      if (cObj && cObj.ts && (!rowTs || cObj.ts > rowTs)) {
        r.lw_mingpan = cObj.mp; r.lw_anpan = cObj.ap; r.lw_ts = cObj.ts;
        if (cObj.prev_ap != null) r._lwPrevAp = cObj.prev_ap;
      } else {
        r.lw_ts = rowTs;
        const pAp = (cObj && cObj.prev_ap != null) ? cObj.prev_ap : null;
        if (pAp != null) r._lwPrevAp = pAp;
        cache[code] = { mp: r.lw_mingpan, ap: r.lw_anpan, ts: rowTs, prev_ap: pAp };
        cacheChanged = true;
      }
      hasLwCnt++;
    } else if (cObj) {
      r.lw_mingpan = cObj.mp; r.lw_anpan = cObj.ap; r.lw_ts = cObj.ts || "";
      if (cObj.prev_ap != null) r._lwPrevAp = cObj.prev_ap;
      hasLwCnt++;
    }
    const hc = holdCache[code];
    if (hc && hc.cleared) { r.hold_cost = null; r.hold_peak = null; r.hold_dd_pct = null; r.hold_half_sell_px = null; r.hold_date = null; }
    else if (Number(r.hold_cost || 0) > 0) {
      const mergedPeak = Math.max(Number(r.hold_peak || 0), Number(r.hold_cost), (hc && Number(hc.peak || 0)) || 0);
      const ddV = Number(r.hold_dd_pct || (hc && hc.dd) || 3.5);
      const halfV = Number(r.hold_half_sell_px || (hc && hc.half) || 0) || null;
      r.hold_peak = mergedPeak; r.hold_dd_pct = ddV; r.hold_half_sell_px = halfV;
      r.hold_time = r.hold_time || (hc && hc.time) || "";
      holdCache[code] = { cost: Number(r.hold_cost), peak: mergedPeak, dd: ddV, half: halfV, date: r.hold_date || (hc && hc.date) || "", time: r.hold_time };
      holdChanged = true;
    } else if (hc && Number(hc.cost || 0) > 0) {
      r.hold_cost = Number(hc.cost); r.hold_peak = Math.max(Number(hc.peak || 0), Number(hc.cost));
      r.hold_dd_pct = Number(hc.dd || 3.5); r.hold_half_sell_px = Number(hc.half || 0) || null;
      r.hold_date = hc.date || ""; r.hold_time = hc.time || ""; if (!isRowSmart(r)) r.source = "manual";
    }
  });
  if (cacheChanged) saveLwCache(cache);
  if (holdChanged) saveHoldCache(holdCache);
  STATE.lw_status = hasLwCnt > 0 ? `老王 ${hasLwCnt}/${rows.length}` : "待抓老王";
  recomputeAndSortAll();
}
function getLedgerCache() {
  try { const arr = JSON.parse(localStorage.getItem(LEDGER_CACHE_KEY) || "[]"); return Array.isArray(arr) ? arr : []; } catch (_) { return []; }
}
function saveLedgerCache(arr) { try { localStorage.setItem(LEDGER_CACHE_KEY, JSON.stringify(arr || [])); } catch (_) {} }

function updateSellPnlPreview() {
  const el = document.getElementById("sellPnlPreview");
  const halfEl = document.getElementById("halfEffPreview");
  const buyP = parseFloat(document.getElementById("holdCostInput").value);
  const halfP = parseFloat((document.getElementById("holdHalfSellInput") || {}).value);
  if (halfEl) {
    if (buyP > 0 && halfP > 0) {
      const locked = (halfP - buyP) / buyP * 100.0 - 0.20;
      const effBe = Math.max(0.01, 2.0 * buyP - halfP * 0.998 + buyP * 0.002);
      const cushionPct = (effBe - buyP) / buyP * 100.0;
      halfEl.style.display = "block";
      halfEl.innerHTML = `🛡️ <b>卖半留半安全垫试算：</b>首半已锁 <b>${locked >= 0 ? "+" : ""}${locked.toFixed(2)}%</b> → 剩余底仓等效保本价降至 <b>${effBe.toFixed(2)} 元</b>（较原成本 ${cushionPct >= 0 ? "+" : ""}${cushionPct.toFixed(1)}%），底仓安心博二板！`;
    } else {
      halfEl.style.display = "none";
    }
  }
  if (!el) return;
  const sellP = parseFloat(document.getElementById("holdSellPriceInput").value);
  if (!(buyP > 0) || !(sellP > 0)) {
    el.innerHTML = "填入买入价与卖出价后自动试算实盘盈亏（扣 0.20% 费用）";
    return;
  }
  const gross = (sellP - buyP) / buyP * 100.0;
  const net = gross - 0.20;
  const cls = net >= 0 ? "up" : "down";
  el.innerHTML = `试算结果：毛盈亏 <b>${gross >= 0 ? "+" : ""}${gross.toFixed(2)}%</b> ｜ 扣费实盘净盈亏 <b class="${cls}">${net >= 0 ? "+" : ""}${net.toFixed(2)}%</b>`;
}

function openHoldModal(code) {
  const cStr = String(code).trim();
  const s = (STATE.rows || []).find(x => String(x.code).trim() === cStr);
  if (!s) return;
  EDIT_HOLD_CODE = cStr;
  document.getElementById("holdModalTitle").textContent = `💼 持仓 / 卖出记账：${s.name}(${cStr})`;
  document.getElementById("holdCostInput").value = s.hold_cost > 0 ? s.hold_cost : "";
  document.getElementById("holdDdInput").value = s.hold_dd_pct > 0 ? s.hold_dd_pct : 3.5;
  document.getElementById("holdPeakInput").value = s.hold_peak > 0 ? s.hold_peak : "";
  const halfInp = document.getElementById("holdHalfSellInput");
  if (halfInp) halfInp.value = s.hold_half_sell_px > 0 ? s.hold_half_sell_px : "";
  const sellInp = document.getElementById("holdSellPriceInput");
  const noteInp = document.getElementById("holdSellNoteInput");
  if (sellInp) sellInp.value = Number(s.price || 0) > 0 ? Number(s.price).toFixed(2) : "";
  if (noteInp) noteInp.value = "";
  updateSellPnlPreview();
  openModal("holdModal");
}

async function syncHoldingToPool(code, name, costVal, peakVal, ddVal, holdDate, halfSellPx=0) {
  if (!getPat() || !REPO) return { ok: false, err: "未绑定遥控钥匙" };
  try {
    await ghUpdateJsonWithRetry("holdings.json", obj => {
      const mp = (obj && typeof obj === "object" && !Array.isArray(obj)) ? Object.assign({}, obj) : {};
      if (costVal > 0) {
        const prev = mp[code] || {};
        mp[code] = {
          code,
          name: name || prev.name || code,
          hold_cost: costVal,
          hold_peak: peakVal,
          hold_dd_pct: ddVal,
          hold_half_sell_px: halfSellPx > 0 ? halfSellPx : null,
          hold_date: prev.hold_date || holdDate,
          hold_time: prev.hold_time || getBjPartsNow().hmStr,
          updated_at: getBjPartsNow().fullStr,
        };
      } else {
        delete mp[code];
      }
      return mp;
    }, costVal > 0 ? `持仓保险箱记录 ${code}` : `持仓保险箱移出 ${code}`, {});

    await ghUpdateJsonWithRetry("stock_pool.json", pool => {
      const list = Array.isArray(pool) ? pool : [];
      let found = false;
      list.forEach(x => {
        if (String(x.code).trim() === code) {
          found = true;
          if (costVal > 0) {
            x.hold_cost = costVal; x.hold_peak = peakVal; x.hold_dd_pct = ddVal; x.hold_date = x.hold_date || holdDate;
            if (halfSellPx > 0) x.hold_half_sell_px = halfSellPx; else delete x.hold_half_sell_px;
            if (x.source !== "smart" && x.group !== "一键智选") x.source = "manual";
          } else {
            delete x.hold_cost; delete x.hold_peak; delete x.hold_dd_pct; delete x.hold_date; delete x.hold_half_sell_px;
          }
        }
      });
      if (!found && costVal > 0) {
        const itNew = {
          code, name: name || code, group: "手动自选", source: "manual", added_date: holdDate,
          hold_cost: costVal, hold_peak: peakVal, hold_dd_pct: ddVal, hold_date: holdDate,
        };
        if (halfSellPx > 0) itNew.hold_half_sell_px = halfSellPx;
        list.unshift(itNew);
      }
      return list;
    }, costVal > 0 ? `设置V15.6持仓守护 ${code}` : `清除持仓 ${code}`, []);
    return { ok: true };
  } catch (e) { return { ok: false, err: explainGhError(e) }; }
}

async function saveHoldingCost() {
  if (!EDIT_HOLD_CODE) return closeModal("holdModal");
  const costVal = parseFloat(document.getElementById("holdCostInput").value);
  if (isNaN(costVal) || costVal <= 0) return alert("请输入大于 0 的有效买入成本价");
  let ddVal = parseFloat(document.getElementById("holdDdInput").value);
  if (isNaN(ddVal) || ddVal < 1.0 || ddVal > 15.0) ddVal = 3.5;
  ddVal = Math.round(ddVal * 10) / 10;
  const code = EDIT_HOLD_CODE;
  const r = (STATE.rows || []).find(x => String(x.code).trim() === code);
  const name = r ? r.name : code;
  const curPx = r ? Number(r.price || 0) : 0;
  const rawPeak = parseFloat(document.getElementById("holdPeakInput").value);
  const rawHalf = parseFloat((document.getElementById("holdHalfSellInput") || {}).value);
  const halfSellPx = (!isNaN(rawHalf) && rawHalf > 0) ? Math.round(rawHalf * 1000) / 1000 : 0;
  const peakVal = Math.round(Math.max(costVal, curPx > 0 ? curPx : 0, (!isNaN(rawPeak) && rawPeak > 0) ? rawPeak : 0) * 1000) / 1000;
  const todayStr = getEffectiveTradeDate() || getBjPartsNow().dateStr;
  const cache = getHoldCache();
  const hTimeNow = (r && r.hold_date === todayStr && r.hold_time) ? r.hold_time : getBjPartsNow().hmStr;
  cache[code] = { cost: costVal, peak: peakVal, dd: ddVal, half: halfSellPx || null, date: (r && r.hold_date) || todayStr, time: hTimeNow };
  saveHoldCache(cache);
  if (r) { r.hold_cost = costVal; r.hold_peak = peakVal; r.hold_dd_pct = ddVal; r.hold_half_sell_px = halfSellPx || null; r.hold_date = r.hold_date || todayStr; r.hold_time = hTimeNow; if (!isRowSmart(r)) r.source = "manual"; }
  closeModal("holdModal");
  recomputeAndSortAll(); renderTable();
  if (OPEN_CHART_CODE === code) updateOpenModalLiveDom();
  showGlobalRefresh(`⏳ 正在将 ${name}(${code}) 持仓成本 ${costVal.toFixed(2)}${halfSellPx > 0 ? "（已卖半@" + halfSellPx.toFixed(2) + "）" : ""} 写入独立保险箱...`, "busy", 0, false);
  const res = await syncHoldingToPool(code, name, costVal, peakVal, ddVal, todayStr, halfSellPx);
  const dOk = await persistStateToGitHub();
  if (res.ok && dOk) showGlobalRefresh(`✅ ${name}(${code}) 已写入独立持仓保险箱（成本 ${costVal.toFixed(2)}），升级代码永不丢失！`, "done", 5000, false);
  else showGlobalRefresh(`⚠️ ${code} 持仓已存本机，云端同步失败（${esc(res.err || "未绑定遥控器")}），请绑钥匙重存！`, "err", 6000, false);
}

async function recordSellAndClose() {
  if (!EDIT_HOLD_CODE) return closeModal("holdModal");
  const code = EDIT_HOLD_CODE;
  const r = (STATE.rows || []).find(x => String(x.code).trim() === code);
  const buyVal = parseFloat(document.getElementById("holdCostInput").value) || (r ? Number(r.hold_cost || 0) : 0);
  const sellVal = parseFloat(document.getElementById("holdSellPriceInput").value);
  const noteVal = String(document.getElementById("holdSellNoteInput").value || "").trim();
  if (!(buyVal > 0)) return alert("请先填写有效的买入成本价（用于计算实盘盈亏）");
  if (!(sellVal > 0)) return alert("请填写有效的卖出成交价");

  const name = r ? r.name : code;
  const sellDate = getEffectiveTradeDate() || getBjPartsNow().dateStr;
  const buyDate = (r && r.hold_date) || sellDate;
  const grossPct = Math.round(((sellVal - buyVal) / buyVal * 100.0) * 100) / 100;
  const netPct = Math.round((grossPct - 0.20) * 100) / 100;
  let holdDays = 1;
  try {
    const d0 = Date.parse(buyDate), d1 = Date.parse(sellDate);
    if (!isNaN(d0) && !isNaN(d1) && d1 >= d0) holdDays = Math.max(0, Math.round((d1 - d0) / 86400000));
  } catch (_) {}

  const tradeRec = {
    id: `TRD_${Date.now()}_${code}`,
    code, name,
    buy_date: buyDate, buy_price: Math.round(buyVal * 1000) / 1000,
    sell_date: sellDate, sell_price: Math.round(sellVal * 1000) / 1000,
    gross_pct: grossPct, net_pct: netPct, hold_days: holdDays,
    pool_type: r ? normalizePoolTypeJs(r.pool_type) : "DIAG",
    score: r ? Number(r.rank_score ?? r.focus_score ?? 0) : 0,
    note: noteVal || (netPct >= 0 ? "实盘止盈平仓" : "实盘止损平仓"),
    closed_at: getBjPartsNow().fullStr,
  };

  // 本机先记录交割单 + 清除当前持仓
  const ledger = getLedgerCache();
  ledger.unshift(tradeRec);
  saveLedgerCache(ledger);
  const cache = getHoldCache();
  cache[code] = { cleared: true };
  saveHoldCache(cache);
  if (r) { r.hold_cost = null; r.hold_peak = null; r.hold_dd_pct = null; r.hold_date = null; }
  closeModal("holdModal");
  recomputeAndSortAll(); renderTable();
  if (OPEN_CHART_CODE === code) updateOpenModalLiveDom();

  showGlobalRefresh(`⏳ 正在写入实盘交割单（${name} 买${buyVal.toFixed(2)}→卖${sellVal.toFixed(2)} · 净${netPct >= 0 ? "+" : ""}${netPct.toFixed(2)}%）...`, "busy", 0, false);
  let ledgerOk = false;
  if (getPat() && REPO) {
    try {
      await ghUpdateJsonWithRetry("trade_ledger.json", arr => {
        const list = Array.isArray(arr) ? arr : [];
        list.unshift(tradeRec);
        return list;
      }, `实盘平仓记账 ${name}(${code}) ${netPct >= 0 ? "+" : ""}${netPct.toFixed(2)}%`, []);
      ledgerOk = true;
    } catch (e) { console.log("写入trade_ledger.json失败:", e.message); }
  }
  const res = await syncHoldingToPool(code, name, 0, 0, 0, "");
  const dOk = await persistStateToGitHub();
  if (ledgerOk && res.ok && dOk) {
    const c2 = getHoldCache(); delete c2[code]; saveHoldCache(c2);
    showGlobalRefresh(`✅ 实盘已平仓记账：<b>${name}</b> 买${buyVal.toFixed(2)}→卖${sellVal.toFixed(2)}（扣费净盈亏 <b>${netPct >= 0 ? "+" : ""}${netPct.toFixed(2)}%</b>），已同步前向追踪池统计！`, "done", 7500, false);
  } else {
    showGlobalRefresh(`⚠️ 已存本机交割单（净${netPct >= 0 ? "+" : ""}${netPct.toFixed(2)}%），云端同步部分失败，请检查遥控钥匙！`, "err", 6500, false);
  }
}

async function clearHoldingCost() {
  if (!EDIT_HOLD_CODE) return closeModal("holdModal");
  const code = EDIT_HOLD_CODE;
  const r = (STATE.rows || []).find(x => String(x.code).trim() === code);
  const name = r ? r.name : code;
  const cache = getHoldCache();
  cache[code] = { cleared: true };
  saveHoldCache(cache);
  if (r) { r.hold_cost = null; r.hold_peak = null; r.hold_dd_pct = null; r.hold_date = null; }
  closeModal("holdModal");
  recomputeAndSortAll(); renderTable();
  if (OPEN_CHART_CODE === code) updateOpenModalLiveDom();
  showStatus(`⏳ 已清除 ${code} 持仓标记（不计入实盘统计），正在同步云端...`, false);
  const res = await syncHoldingToPool(code, name, 0, 0, 0, "");
  const dOk = await persistStateToGitHub();
  if (res.ok && dOk) { const c2 = getHoldCache(); delete c2[code]; saveHoldCache(c2); showStatus(`✅ 已清除 ${code} 持仓误录并同步云端。`, false); }
  else showStatus(`⚠️ 已在本机清除，但云端同步失败（${esc(res.err || "网络超时")}）。`, "warn");
}
function isRowSmart(r) {
  return Boolean(r && (r.source === "smart" || r.group === "一键智选"));
}
function isRowManualOnly(r) {
  return Boolean(r && r.source === "manual" && !isRowSmart(r));
}
function isRowPassedCoreAndLw(r) {
  if (!r) return false;
  const fr = getStockFailReasonsJs(r);
  return (!fr.isPrep) && (!fr.hasHardFail) && (!fr.needLwOnly);
}
function isRowNeedLwInDrawer(r) {
  if (!r || isRowHold(r) || isRowManualOrSmart(r)) return false;
  const fr = getStockFailReasonsJs(r);
  return (!fr.isPrep) && fr.needLwOnly;
}
function isRowFailedInDrawer(r) {
  if (!r || isRowHold(r) || isRowManualOrSmart(r)) return false;
  const fr = getStockFailReasonsJs(r);
  return (!fr.isPrep) && fr.hasHardFail;
}
function isRowT1Buy(r) {
  if (!r || isRowHold(r) || isRowManualOrSmart(r)) return false;
  return isT1DipWatchRow(r) && isRowPassedCoreAndLw(r);
}
function isRowLowDeadAuto(r) {
  if (!r || isRowHold(r) || isRowSmart(r) || isRowManualOnly(r)) return false;
  const pt = normalizePoolTypeJs(r.pool_type);
  if (pt === "COIL_PREP") return false;
  const ctx = getLiveTimeContext();
  const estHsl = (ctx.isLive && ctx.volRatio > 0.08) ? (Number(r.hsl || 0) / ctx.volRatio) : Number(r.hsl || 0);
  if (!r.is_zt && Number(r.hsl || 0) > 0 && estHsl < MIN_ACTIVE_TURNOVER) return true;
  if (hasAnyLwValueJs(r) && !isRowT1Buy(r) && Number(r.rank_score || 0) < ELITE_MIN_VERIFIED_SCORE) return true;
  return false;
}
function isRowT0New(r) {
  if (!r || isRowHold(r) || isRowManualOrSmart(r) || isT1DipWatchRow(r)) return false;
  return isRowPassedCoreAndLw(r);
}
function isRowDrawer(r) {
  if (!r || isRowHold(r) || isRowManualOrSmart(r)) return false;
  if (isRowT1Buy(r) || isRowT0New(r)) return false;
  return true;
}
function isRowManualOrSmart(r) {
  return Boolean(r && !isRowHold(r) && (isRowSmart(r) || isRowManualOnly(r)));
}
function updateFilterHighlights() {
  const tabMap = { hold: "tabHold", t1_buy: "tabT1", t0_new: "tabT0", manual_smart: "tabManualSmart", drawer: "tabDrawer" };
  Object.entries(tabMap).forEach(([k, id]) => { const el = document.getElementById(id); if (el) el.classList.toggle("active", VIEW_TAB === k); });
  const dBar = document.getElementById("drawerCtrlBar");
  if (dBar) dBar.classList.toggle("show", VIEW_TAB === "drawer");
  [["all", "drSubAll"], ["need_lw", "drSubNeedLw"], ["failed", "drSubFail"], ["prep", "drSubPrep"]].forEach(([k, id]) => {
    const el = document.getElementById(id);
    if (el) {
      el.style.background = DRAWER_SUB === k ? "#0f172a" : "#f8fafc";
      el.style.color = DRAWER_SUB === k ? "#facc15" : "#334155";
    }
  });
}
function setViewTab(tab) {
  USER_CHOSE_TAB = true;
  if (tab === "smart" || tab === "manual") tab = "manual_smart";
  if (tab === "focus" || tab === "elite" || tab === "buy") tab = "t0_new";
  if (tab === "prep" || tab === "kick" || tab === "wait") tab = "drawer";
  VIEW_TAB = tab;
  updateFilterHighlights();
  renderTable();
}
function isRowElitePool(r) {
  const pt = normalizePoolTypeJs(r && r.pool_type);
  return V156_ELITE_POOLS.includes(pt) || (r && r.lw_keep === true && pt !== "COIL_PREP" && pt !== "DRAGON" && pt !== "DIAG");
}
function getRowsForTab(tab) {
  const rows = STATE.rows || [];
  if (tab === "hold") return rows.filter(isRowHold);
  if (tab === "t1_buy") return rows.filter(isRowT1Buy);
  if (tab === "t0_new") return rows.filter(isRowT0New);
  if (tab === "manual_smart" || tab === "smart" || tab === "manual") return rows.filter(isRowManualOrSmart);
  if (tab === "drawer") {
    const allD = rows.filter(isRowDrawer);
    if (DRAWER_SUB === "need_lw") return allD.filter(isRowNeedLwInDrawer);
    if (DRAWER_SUB === "failed") return allD.filter(isRowFailedInDrawer);
    if (DRAWER_SUB === "prep") return allD.filter(r => normalizePoolTypeJs(r.pool_type) === "COIL_PREP");
    return allD;
  }
  return rows;
}
function getVisibleRows() { return getRowsForTab(VIEW_TAB); }
function goFetchSmartLaowang() {
  const rows = STATE.rows || [];
  const needLwDrawer = rows.filter(isRowNeedLwInDrawer);
  const t0t1Need = rows.filter(r => (isRowT0New(r) || isRowT1Buy(r)) && (!hasAnyLwValueJs(r) || r._lwExp || r._lwWarn));
  let target = Array.from(new Set(needLwDrawer.concat(t0t1Need)));
  if (!target.length) {
    target = rows.filter(r => isRowHold(r) || isRowT1Buy(r) || isRowT0New(r) || isRowManualOrSmart(r));
  }
  if (!target.length) return alert("当前没有需要验资的股票");
  goFetchLaowang(target.map(r => String(r.code).trim()));
}
async function unifiedSmartRefresh() {
  const btn = document.getElementById("btnLocalRefresh");
  if (btn) { btn.disabled = true; btn.textContent = "⏳ 本地秒算..."; }
  const t0 = Date.now();
  showGlobalRefresh("⚡ 正在刷新最新现价并本地增量重算四联图（无需等云端）...", "fast", 0, false);
  try {
    const visCodes = getVisibleRows().map(r => String(r.code).trim()).filter(Boolean);
    const allCodes = (STATE.rows || []).map(r => String(r.code).trim()).filter(Boolean);
    const qtNew = await fetchQtBatchPromise(allCodes);
    (STATE.rows || []).forEach(r => {
      const q = qtNew[String(r.code).trim()];
      if (q && q.price > 0) {
        r.price = q.price; r.prev_close = q.prev; r.day_open = q.open; r.day_high = q.high; r.day_low = q.low;
        r.change_pct = q.chg; r.hsl = q.hsl;
        if (q.amtWan > 0) { r.raw_amt_wan = q.amtWan; r.amt_wan = q.amtWan; }
      }
    });
    LAST_LIVE_MS = Date.now(); LAST_LIVE_TIME = getBjPartsNow().timeStr;
    const calcTargets = visCodes.length ? visCodes.slice(0, 16) : allCodes.slice(0, 12);
    const okCnt = await runLocalFourChartsBatch(calcTargets, false);
    fetchIndustriesForPool();
    fetchAnnouncementsForPool();
    fetchLiveNewsRadar(true);
    const costSec = ((Date.now() - t0) / 1000).toFixed(1);
    showGlobalRefresh(`✅ 本地增量刷新完成（${costSec}秒 · 已实时重算 ${okCnt} 只四联图与评分）`, "done", 3800, false);
  } catch (e) {
    showGlobalRefresh("⚠️ 本地刷新异常：" + esc((e && e.message) || e), "err", 4500, false);
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = "🔄 刷新"; }
  }
}
function openClearExpiredModal() {
  if (!requirePat()) return;
  const list = (STATE.rows || []).filter(isRowFailedInDrawer).map(r => String(r.code).trim());
  if (!list.length) return showStatus("ℹ️ 当前没有不符合条件的待清股票。", false);
  PENDING_DEL_CODES = list;
  document.getElementById("delConfirmText").innerHTML = `确定一键清空 <b>${list.length}</b> 只「❌ 不符合条件/过期」股票吗？（绝不会删你的持仓、T+1可买、今日新选、⏳待验老王、诊股自选与🔭蓄势预备池）`;
  openModal("deleteModal");
}
function handleTabTap(tab) {
  const now = Date.now();
  const isDouble = (LAST_TAB_TAP.tab === tab && (now - LAST_TAB_TAP.ts) <= 420);
  LAST_TAB_TAP = { tab, ts: now };
  setViewTab(tab);
  if (isDouble) {
    LAST_TAB_TAP = { tab: "", ts: 0 };
    openCategoryDetailModal(tab);
  }
}
function openCategoryDetailModal(tab) {
  const list = getRowsForTab(tab);
  const title = TAB_TITLE_MAP[tab] || "📋 股票列表";
  if (!list.length) {
    showStatus(`ℹ️ 「${title}」当前暂无股票，无法弹出切换窗。`, "warn");
    return;
  }
  MODAL_NAV_CODES = list.map(r => String(r.code).trim()).filter(Boolean);
  MODAL_NAV_TITLE = title;
  openStockModal(MODAL_NAV_CODES[0], "brief");
}
async function promoteToManual(code) {
  const cStr = String(code || "").trim();
  if (!cStr) return;
  const r = (STATE.rows || []).find(x => String(x.code).trim() === cStr);
  if (!r) return;
  r.source = "manual";
  r.group = "手动自选";
  recomputeAndSortAll();
  renderTable();
  if (OPEN_CHART_CODE === cStr) updateOpenModalLiveDom();
  showGlobalRefresh(`✅ 已将 <b>${esc(r.name)}(${esc(cStr)})</b> 加入「📌 自选」！（正在后台同步云端）`, "done", 3500, false);
  if (getPat() && REPO) {
    try {
      const today = getBjPartsNow().dateStr;
      await ghUpdateJsonWithRetry("stock_pool.json", pool => {
        const list = Array.isArray(pool) ? pool : [];
        const hit = list.find(x => String(x.code).trim() === cStr);
        if (hit) { hit.source = "manual"; hit.group = "手动自选"; }
        else list.unshift({ code: cStr, name: r.name, group: "手动自选", source: "manual", added_date: today });
        return list;
      }, `一键智选加入自选 ${cStr}`, []);
      await persistStateToGitHub();
    } catch (e) { console.log("加入自选同步云端跳过:", e.message); }
  }
}
function _mergeChartsKeepLocal(incoming) {
  if (!incoming || typeof incoming !== "object") return;
  const merged = Object.assign({}, incoming);
  Object.keys(CHARTS_MAP || {}).forEach(k => {
    const cur = CHARTS_MAP[k];
    if (cur && cur._local_ts && (!merged[k] || !merged[k].dates || (cur.dates && merged[k].dates && cur.dates[cur.dates.length - 1] >= merged[k].dates[merged[k].dates.length - 1]))) {
      merged[k] = cur;
    }
  });
  CHARTS_MAP = merged;
}
async function ensureChartsLoaded(forceReload=false, requireCode="") {
  const needCode = String(requireCode || "").trim();
  const hasNeeded = !needCode || Boolean(CHARTS_MAP && CHARTS_MAP[needCode]);
  if (CHARTS_LOADED && !forceReload && hasNeeded) return CHARTS_MAP;
  if (CHARTS_LOADING_PROMISE && !forceReload && hasNeeded) return CHARTS_LOADING_PROMISE;
  CHARTS_LOADING_PROMISE = (async () => {
    if (getPat() && REPO && (forceReload || (needCode && !(CHARTS_MAP && CHARTS_MAP[needCode])))) {
      try {
        const chData = await ghGetRawJsonFile("docs/charts.json");
        if (chData && typeof chData === "object") { _mergeChartsKeepLocal(chData); CHARTS_LOADED = true; return CHARTS_MAP; }
      } catch (_) {}
    }
    try {
      const resp = await fetch("./charts.json?_=" + Date.now(), { cache: "no-store" });
      if (resp.ok) {
        const c = await resp.json();
        if (c && typeof c === "object") {
          _mergeChartsKeepLocal(c); CHARTS_LOADED = true;
          if (!needCode || CHARTS_MAP[needCode]) return CHARTS_MAP;
        }
      }
    } catch (_) {}
    if (getPat() && REPO) {
      try {
        const chData = await ghGetRawJsonFile("docs/charts.json");
        if (chData && typeof chData === "object") { _mergeChartsKeepLocal(chData); CHARTS_LOADED = true; }
      } catch (_) {}
    }
    return CHARTS_MAP;
  })();
  try { return await CHARTS_LOADING_PROMISE; } finally { CHARTS_LOADING_PROMISE = null; }
}
async function refreshLocalFourCharts() {
  const btn = document.getElementById("btnLocalRefresh");
  if (btn) { btn.disabled = true; btn.textContent = "⏳ 刷新中..."; }
  try {
    try {
      const r1 = await fetch("./data.json?_=" + Date.now(), { cache: "no-store" });
      if (r1.ok) { const d = await r1.json(); if (d && Array.isArray(d.rows)) { STATE = d; if (!STATE.tech_date) STATE.tech_date = STATE.trade_date || ""; if (!STATE.lw_date) STATE.lw_date = STATE.trade_date || ""; STALE_WARNED = false; } }
    } catch (_) {}
    await ensureChartsLoaded(true);
    mergeCachedLaowangIntoState();
    refreshLiveQuotes(true);
    fetchIndustriesForPool();
    fetchAnnouncementsForPool();
  } finally { if (btn) { btn.disabled = false; btn.textContent = "🔄 刷新四图(免遥控)"; } }
}
function saveReturnModalCode(code) {
  const c = String(code || "").trim();
  try {
    if (c) {
      const payload = JSON.stringify({ code: c, ts: Date.now() });
      localStorage.setItem(RETURN_MODAL_KEY, payload);
      sessionStorage.setItem(RETURN_MODAL_KEY, payload);
    } else {
      localStorage.removeItem(RETURN_MODAL_KEY);
      sessionStorage.removeItem(RETURN_MODAL_KEY);
    }
  } catch (_) {}
}
function peekReturnModalCode() {
  try {
    const raw = sessionStorage.getItem(RETURN_MODAL_KEY) || localStorage.getItem(RETURN_MODAL_KEY) || "";
    if (!raw) return "";
    const obj = JSON.parse(raw);
    if (!obj || !obj.code) return "";
    if ((Date.now() - Number(obj.ts || 0)) > 20 * 60 * 1000) { saveReturnModalCode(""); return ""; }
    return String(obj.code).trim();
  } catch (_) { return ""; }
}
function goFetchLaowang(customCodes, returnCodeOverride="") {
  const rows = STATE.rows || [];
  const codes = Array.isArray(customCodes) && customCodes.length ? customCodes.map(c => String(c).trim()).filter(Boolean) : rows.map(r => String(r.code).trim()).filter(Boolean);
  if (!codes.length) return alert("当前股票池为空，请先选股或加股");
  const retCode = String(returnCodeOverride || OPEN_CHART_CODE || "").trim();
  saveReturnModalCode(retCode);
  const backUrl = location.origin + location.pathname;
  showStatus(`🚀 正在携带 ${codes.length} 只股票前往老王抓取明暗盘${retCode ? "（验完自动回到该股诊断页）" : ""}...`, false);
  location.href = `https://stock.ossec.cn/tools#dwl_codes=${encodeURIComponent(codes.join(","))}&dwl_back=${encodeURIComponent(backUrl)}`;
}
function goFetchPendingLaowang() {
  const rows = STATE.rows || [];
  if (!rows.length) return alert("当前股票池为空，请先选股或加股");
  const needCodes = rows.filter(r => {
    const hasLw = (r.lw_mingpan != null && String(r.lw_mingpan).trim() !== "") || (r.lw_anpan != null && String(r.lw_anpan).trim() !== "");
    return (!hasLw && !isRowKick(r)) || Boolean(r._lwExp || r._lwWarn);
  }).map(r => String(r.code).trim());
  goFetchLaowang(needCodes.length > 0 ? needCodes : rows.map(r => String(r.code).trim()));
}
function openImportModal() { document.getElementById("importText").value = ""; openModal("importModal"); }
async function ghReq(path, method="GET", body=null) {
  const pat = getPat();
  if (!pat) throw new Error("未绑定遥控钥匙");
  if (!REPO || REPO.indexOf("/") === -1) throw new Error("未识别到 GitHub 仓库名");
  const suffix = path ? "/" + path.replace(/^\/+/, "") : "";
  const sep = suffix.includes("?") ? "&" : "?";
  const url = `https://api.github.com/repos/${REPO}${suffix}${method === "GET" ? sep + "_=" + Date.now() : ""}`;
  const opts = { method, headers: { "Authorization": "Bearer " + pat, "Accept": "application/vnd.github+json" } };
  if (body) { opts.headers["Content-Type"] = "application/json"; opts.body = JSON.stringify(body); }
  const resp = await fetch(url, opts);
  if (resp.status === 204) return {};
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) { const err = new Error(data.message || ("HTTP " + resp.status)); err.status = resp.status; throw err; }
  return data;
}
const WF_CACHE_KEY = "DWL_WF_INFO_V1";
async function resolveWorkflowInfo(forceRefresh=false) {
  if (!forceRefresh) {
    try {
      const c = JSON.parse(localStorage.getItem(WF_CACHE_KEY) || "null");
      if (c && c.repo === REPO && c.id && (Date.now() - Number(c.ts || 0)) < 7 * 86400 * 1000) return c;
    } catch (_) {}
  }
  const res = await ghReq("actions/workflows");
  const wfs = (res.workflows || []).filter(w => w.state === "active");
  if (!wfs.length) throw new Error("仓库 .github/workflows/ 下没有已启用的工作流文件");
  const picked = wfs.find(w => (w.path || "").endsWith("/system.yml")) || wfs.find(w => /V9|V10|V11|V13|V14|V15|选股|盯盘/i.test(w.name || "")) || wfs[0];
  try { localStorage.setItem(WF_CACHE_KEY, JSON.stringify({ repo: REPO, id: picked.id, name: picked.name, path: picked.path, ts: Date.now() })); } catch (_) {}
  return picked;
}
async function ghGetRawJsonFile(filePath) {
  const pat = getPat();
  if (!pat) throw new Error("未绑定遥控钥匙");
  if (!REPO || REPO.indexOf("/") === -1) throw new Error("未识别到 GitHub 仓库名");
  const url = `https://api.github.com/repos/${REPO}/contents/${filePath}?ref=main&_=${Date.now()}`;
  const resp = await fetch(url, {
    method: "GET",
    headers: { "Authorization": "Bearer " + pat, "Accept": "application/vnd.github.raw" }
  });
  if (!resp.ok) { const err = new Error("HTTP " + resp.status); err.status = resp.status; throw err; }
  return await resp.json();
}
async function ghGetJsonFile(filePath) {
  const res = await ghReq(`contents/${filePath}?ref=main`);
  if (res && res.content) {
    return { sha: res.sha, data: JSON.parse(b64ToUtf8(res.content)) };
  }
  const rawData = await ghGetRawJsonFile(filePath);
  return { sha: res && res.sha ? res.sha : null, data: rawData };
}
async function ghPutFile(filePath, contentB64, message, sha=null) {
  const payload = { message, content: contentB64, branch: "main" };
  if (sha) payload.sha = sha;
  return await ghReq(`contents/${filePath}`, "PUT", payload);
}
let GH_WRITE_QUEUE = Promise.resolve();
function enqueueGhWrite(taskFn) {
  const run = GH_WRITE_QUEUE.then(taskFn, taskFn);
  GH_WRITE_QUEUE = run.catch(() => {});
  return run;
}
async function ghUpdateJsonWithRetry(filePath, modifierFn, commitMsg, defaultVal=[]) {
  return enqueueGhWrite(async () => {
    for (let attempt = 0; attempt < 3; attempt++) {
      let sha = null, data = defaultVal;
      try { const res = await ghGetJsonFile(filePath); sha = res.sha; data = res.data; }
      catch (e) { if (e.status !== 404) throw e; }
      const nextData = modifierFn(data);
      try { await ghPutFile(filePath, utf8ToB64(JSON.stringify(nextData, null, 2)), commitMsg, sha); return nextData; }
      catch (e) {
        if ((e.status === 409 || e.status === 422) && attempt < 2) {
          await new Promise(r => setTimeout(r, 350 * (attempt + 1)));
          continue;
        }
        throw e;
      }
    }
  });
}
async function persistStateToGitHub() {
  if (!getPat() || !REPO) return false;
  try {
    const cleanRows = (STATE.rows || []).map(r => {
      const copy = Object.assign({}, r);
      delete copy._hold; delete copy._pa; delete copy._hub; delete copy._annMine; delete copy._lwStrong; delete copy._lwAge; delete copy._lwExp; delete copy._lwWarn; delete copy._wash; delete copy._lwPrevAp; delete copy._newsAlert; delete copy._newsList; delete copy._hwPass; delete copy._hwReason; delete copy._v17;
      return copy;
    });
    await ghUpdateJsonWithRetry("docs/data.json", () => Object.assign({}, STATE, { rows: cleanRows }), "同步V14.0看板状态与行情中枢", {});
    return true;
  } catch (e) { console.log("同步data.json失败:", e.message); return false; }
}
async function importLaowangText(raw, isAuto, extraHubMsg="") {
  const rows = STATE.rows || [], mapByCode = {};
  rows.forEach(r => { mapByCode[String(r.code).trim()] = r; });
  const cache = getLwCache(), nowFull = getBjPartsNow().fullStr;
  let matched = 0;
  String(raw || "").split(/[\r\n;]+/).forEach(line => {
    const clean = line.trim(); if (!clean) return;
    const parts = clean.split(/[\s,，\t]+/);
    const code = (parts[0] || "").trim(), r = mapByCode[code];
    if (!r) return;
    const mpStr = (parts[1] || "").trim(), apStr = (parts[2] || "").trim();
    const oldApW = parseToWan(r.lw_anpan);
    const prevApSave = (!isNaN(oldApW) && r.lw_ts && r.lw_ts !== nowFull) ? oldApW : ((cache[code] && cache[code].prev_ap != null) ? cache[code].prev_ap : null);
    if (mpStr && mpStr !== "ERR") r.lw_mingpan = mpStr;
    if (apStr && apStr !== "ERR") r.lw_anpan = apStr;
    if (prevApSave != null) r._lwPrevAp = prevApSave;
    r.lw_ts = nowFull;
    cache[code] = { mp: r.lw_mingpan, ap: r.lw_anpan, ts: nowFull, prev_ap: prevApSave };
    matched++;
  });
  if (matched > 0) {
    STATE.lw_date = getEffectiveTradeDate();
    saveLwCache(cache);
    recomputeAndSortAll();
    const prunedCnt = await autoPruneKickedAutoRows();
    recomputeAndSortAll();
    const curRows = STATE.rows || [];
    const anyStale = curRows.some(isRowStaleTech);
    if (curRows.some(isRowT0New) && !anyStale) { VIEW_TAB = "t0_new"; USER_CHOSE_TAB = true; }
    const totalLw = curRows.filter(r => r.lw_mingpan != null || r.lw_anpan != null).length;
    const buyCnt = curRows.filter(isRowBuy).length;
    STATE.lw_status = `老王 ${totalLw}/${curRows.length}`;
    STATE.update_time = getBjPartsNow().hmStr;
    renderTable();
    const cloudSaved = await persistStateToGitHub();
    const verifiedTop90 = curRows.filter(r => {
      const rk = Number(r.rank_score ?? r.focus_score ?? 0);
      const mp = parseToWan(r.lw_mingpan), ap = parseToWan(r.lw_anpan);
      const hasL = !isNaN(mp) || !isNaN(ap);
      if (!hasL || rk < 90) return false;
      const m = isNaN(mp) ? 0 : mp, a = isNaN(ap) ? 0 : ap;
      return a > 0 && ((m > 0) || (m + a >= 0) || (a >= Math.abs(m) * 0.55));
    });
    let fwdArchiveTip = "";
    if (cloudSaved && verifiedTop90.length > 0 && getPat() && REPO) {
      fwdArchiveTip = ` ｜ 🏆 ${verifiedTop90.length} 只老王验资≥90分尖子股正后台自动入库「前向追踪池」！`;
      (async () => {
        try {
          const wf = await resolveWorkflowInfo();
          await ghReq(`actions/workflows/${wf.id}/dispatches`, "POST", { ref: "main", inputs: { run_mode: "forward_track" } });
          showGlobalRefresh(`🏆 老王验资≥90分尖子股（${verifiedTop90.map(x => x.name).join("、")}）已触发自动入库「📊 前向追踪池」，约25秒同步生效！`, "done", 8000, false);
        } catch (err) { console.log("自动入库前向追踪池跳过:", err.message); }
      })();
    }
    const tip = cloudSaved ? "并已同步云端与本机" : "并已保存在本机";
    const kickNowCnt = curRows.filter(isRowKick).length;
    const pruneTxt = kickNowCnt > 0 ? `（另有 ${kickNowCnt} 只未通过终审已归入「⚠️ 淘汰待删」，绝不自动删，可随时手动清理）` : "";
    if (anyStale) showStatus(`⚠️ 已保存 ${matched} 只老王数据（${nowFull.slice(11, 16)}）${extraHubMsg}${tip}，但四图仍为 ${STATE.tech_date} 旧数据，请点顶部「☁️ 四图 · 点我重算」！`, "warn");
    else showStatus(`✅ ${isAuto ? "老王终筛完成！" : "导入并终筛完成！"}更新 ${matched} 只（${nowFull.slice(11, 16)}）${extraHubMsg} → V14双梯队达标共 ${buyCnt} 只${tip}${fwdArchiveTip}。${pruneTxt}`, false);
  }
  return matched;
}
async function applyBatchImport() {
  const raw = document.getElementById("importText").value.trim();
  if (!raw) return alert("请先粘贴老王数据");
  if ((await importLaowangText(raw, false)) > 0) closeModal("importModal");
  else alert("未匹配到监控池股票代码，请检查格式：代码,明盘,暗盘");
}
async function receiveLaowangFromHash() {
  const h = location.hash || "";
  if (!h.includes("dwl_lw=") && !h.includes("dwl_hub=")) return false;
  const params = new URLSearchParams(h.replace(/^#/, ""));
  const lwPayload = params.get("dwl_lw") || "";
  const hubPayload = params.get("dwl_hub") || "";
  try { history.replaceState(null, "", location.pathname + location.search); } catch (_) {}
  let hubMsg = "", hubSaved = false;
  if (hubPayload) {
    try {
      const parsedHub = JSON.parse(hubPayload);
      if (parsedHub && typeof parsedHub === "object") {
        parsedHub.d = getEffectiveTradeDate() || parsedHub.d || getBjPartsNow().dateStr;
        if (!parsedHub.ts) parsedHub.ts = getBjPartsNow().fullStr;
        const prev = getActiveHub() || {};
        const merged = {
          d: parsedHub.d, ts: parsedHub.ts,
          m: parsedHub.m || prev.m || null,
          z: parsedHub.z || prev.z || null,
          us: (Array.isArray(parsedHub.us) && parsedHub.us.length) ? parsedHub.us : (prev.us || []),
          top: (Array.isArray(parsedHub.top) && parsedHub.top.length) ? parsedHub.top : (prev.top || []),
          bot: (Array.isArray(parsedHub.bot) && parsedHub.bot.length) ? parsedHub.bot : (prev.bot || []),
          hot: (Array.isArray(parsedHub.hot) && parsedHub.hot.length) ? parsedHub.hot : (prev.hot || []),
        };
        STATE.lw_hub = merged;
        saveHubCache(merged);
        hubSaved = true;
        const okParts = [];
        if (merged.m) okParts.push("宏观");
        if (merged.z) okParts.push("情绪");
        if (merged.us && merged.us.length) okParts.push("美股");
        if (merged.top && merged.top.length) okParts.push(`主线${merged.top.length}`);
        if (merged.hot && merged.hot.length) okParts.push(`热榜${merged.hot.length}`);
        hubMsg = ` + 📡中枢(${okParts.join("/") || "已同步"})`;
      }
    } catch (e) { console.log("解析dwl_hub失败:", e.message); }
  }
  let lwMatched = 0;
  if (lwPayload) lwMatched = await importLaowangText(lwPayload, true, hubMsg);
  if (hubSaved && lwMatched === 0) {
    recomputeAndSortAll();
    renderTable();
    const cloudOk = await persistStateToGitHub();
    showStatus(`✅ 已接收并联动老王行情中枢${hubMsg}（${cloudOk ? "已同步云端与本机" : "已存本机"}）！`, false);
  }
  if (hubSaved) fetchIndustriesForPool();
  return lwMatched > 0 || hubSaved;
}
function updateSelectUI() {
  const rows = STATE.rows || [], validSet = new Set(rows.map(r => String(r.code).trim()));
  for (const c of Array.from(SELECTED_CODES)) if (!validSet.has(c)) SELECTED_CODES.delete(c);
  const btn = document.getElementById("btnBatchDel");
  if (btn) btn.textContent = SELECTED_CODES.size > 0 ? `🗑️ 批量删除(${SELECTED_CODES.size})` : "🗑️ 批量删除";
  const vis = getVisibleRows(), chkAll = document.getElementById("chkAll");
  if (chkAll) chkAll.checked = vis.length > 0 && vis.every(r => SELECTED_CODES.has(String(r.code).trim()));
}
function toggleRowSelect(code, checked) { const c = String(code).trim(); if (checked) SELECTED_CODES.add(c); else SELECTED_CODES.delete(c); updateSelectUI(); }
function toggleSelectAll(checked) {
  getVisibleRows().forEach(r => { const c = String(r.code).trim(); if (checked) SELECTED_CODES.add(c); else SELECTED_CODES.delete(c); });
  document.querySelectorAll(".row-chk").forEach(el => { el.checked = checked; });
  updateSelectUI();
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
  if (!list.length) return showStatus("ℹ️ 请先勾选股票左侧方框，再点批量删除。", false);
  PENDING_DEL_CODES = list;
  const names = (STATE.rows || []).filter(r => SELECTED_CODES.has(String(r.code).trim())).map(r => `${r.name}(${r.code})`);
  document.getElementById("delConfirmText").innerHTML = `确定批量移出以下 <b>${list.length}</b> 只股票吗？<br><span style="color:#0f172a;">${esc(names.slice(0, 6).join("、") + (names.length > 6 ? ` 等共 ${names.length} 只` : ""))}</span>`;
  openModal("deleteModal");
}
async function executeDelete() {
  if (!PENDING_DEL_CODES.length) return closeModal("deleteModal");
  const delSet = new Set(PENDING_DEL_CODES), btn = document.getElementById("btnConfirmDel");
  btn.disabled = true; btn.textContent = "删除中...";
  showStatus(`正在移出 ${delSet.size} 只股票...`, false);
  try {
    await ghUpdateJsonWithRetry("stock_pool.json", pool => (Array.isArray(pool) ? pool.filter(x => !delSet.has(String(x.code).trim())) : []), `网页删除股票 ${delSet.size} 只`, []);
    STATE.rows = (STATE.rows || []).filter(r => !delSet.has(String(r.code).trim()));
    const cache = getLwCache(), hCache = getHoldCache(), lcCache = getLocalCalcCache();
    delSet.forEach(c => { delete cache[c]; delete hCache[c]; delete lcCache[c]; SELECTED_CODES.delete(c); });
    saveLwCache(cache); saveHoldCache(hCache); saveLocalCalcCache(lcCache);
    recomputeAndSortAll(); renderTable(); closeModal("deleteModal");
    await persistStateToGitHub();
    showStatus(`✅ 已移出 ${delSet.size} 只股票并同步云端保存！`, false);
  } catch (e) { closeModal("deleteModal"); showStatus(`❌ 删除失败：${esc(explainGhError(e))}`, "err"); }
  finally { btn.disabled = false; btn.textContent = "确认删除"; PENDING_DEL_CODES = []; }
}
function buildPriceRulerHtml(s, pa) {
  const price = Number(s.price || 0), z = pa.z;
  const isHoldNow = isRowHold(s);
  if (isHoldNow && Number(s.hold_cost || 0) > 0 && price > 0) {
    const h = s._hold || evaluateHoldingAlert(s, pa);
    const hc = Number(s.hold_cost);
    const stop45 = Math.round(hc * 0.955 * 100) / 100;
    const bePx = Math.round(Number((h && h.effBreakeven) || (hc * 1.002)) * 100) / 100;
    const split30 = Math.round(hc * 1.030 * 100) / 100;
    const lock5 = Math.round(hc * 1.050 * 100) / 100;
    const sellHi = Math.round(hc * 1.060 * 100) / 100;
    const vals = [price, stop45, bePx, split30, sellHi];
    const rawMin = Math.min(...vals), rawMax = Math.max(...vals);
    const span = Math.max(rawMax - rawMin, price * 0.05);
    const minP = rawMin - span * 0.12, maxP = rawMax + span * 0.12;
    const toPct = (v) => Math.max(2, Math.min(98, ((v - minP) / (maxP - minP)) * 100));
    const xStop = toPct(stop45), xBe = toPct(bePx), xSp = toPct(split30), xHi = toPct(sellHi), xCur = toPct(price);
    const curStage = price < stop45 ? "🚨已破-4.5%止损" : (price >= sellHi ? "🔥已达+6%移动锁利" : (price >= split30 ? "🎯已达+3%卖半区" : (price >= bePx ? "🛡️保本线之上" : "🔵成本区守防针损")));
    return `
      <div class="ruler-card" style="padding:8px 10px;margin-bottom:9px;">
        <div class="ruler-hd" style="margin-bottom:4px;">
          <span>💼 持仓成本防守尺（成本 ${hc.toFixed(2)} · 现价 ${price.toFixed(2)}）</span>
          <span class="ruler-stage">${esc(curStage)}</span>
        </div>
        <div class="ruler-wrap" style="padding:18px 4px 4px 4px;">
          <div class="ruler-dot-lbl" style="left:${xCur}%;">现 ${price.toFixed(2)}</div>
          <div class="ruler-track">
            <div class="ruler-seg" style="left:0%;width:${xStop}%;background:rgba(239,68,68,0.72);border-radius:999px 0 0 999px;"></div>
            <div class="ruler-seg" style="left:${xStop}%;width:${Math.max(2, xBe - xStop)}%;background:rgba(59,130,246,0.5);"></div>
            <div class="ruler-seg" style="left:${xBe}%;width:${Math.max(2, xSp - xBe)}%;background:rgba(34,197,94,0.65);"></div>
            <div class="ruler-seg" style="left:${xSp}%;width:${Math.max(2, xHi - xSp)}%;background:rgba(249,115,22,0.82);"></div>
            <div class="ruler-seg" style="left:${xHi}%;width:${Math.max(0, 100 - xHi)}%;background:rgba(56,189,248,0.55);border-radius:0 999px 999px 0;"></div>
            <div class="ruler-dot" style="left:${xCur}%;"></div>
          </div>
        </div>
        <div class="ruler-labels" style="margin-top:6px;">
          <div class="rl-item ${price < stop45 ? 'active-zone' : ''}">
            <div class="k">🔴 防针止损(-4.5%)</div><div class="v b-bad">&lt; ${stop45.toFixed(2)}</div>
          </div>
          <div class="rl-item ${(price >= stop45 && price < split30) ? 'active-zone' : ''}">
            <div class="k">${h && h.halfSold ? "🛡️ 剩半保本" : "🛡️ 卖10保本"}</div><div class="v b-hi">${bePx.toFixed(2)}</div>
          </div>
          <div class="rl-item ${(price >= split30 && price < sellHi) ? 'active-zone' : ''}">
            <div class="k">🎯 卖7半(+3%)</div><div class="v b-good">${split30.toFixed(2)}</div>
          </div>
          <div class="rl-item ${price >= sellHi ? 'active-zone' : ''}">
            <div class="k">👑 卖10锁(+5%)</div><div class="v b-warn">${lock5.toFixed(2)}</div>
          </div>
        </div>
      </div>
    `;
  }
  if (!(price > 0) || !(z.stop_line > 0) || !(z.sell_hi > 0)) return "";
  const isTomPlan = (!isHoldNow && !z.is_prep && !z.is_t1_watch);
  const canBuyNow = isAllowedToBuyToday(s, pa);
  const vals = [price, z.stop_line, z.buy_lo, z.buy_hi, z.sell_lo, z.sell_hi];
  const rawMin = Math.min(...vals), rawMax = Math.max(...vals);
  const span = Math.max(rawMax - rawMin, price * 0.05);
  const minP = rawMin - span * 0.12, maxP = rawMax + span * 0.12;
  const toPct = (v) => Math.max(2, Math.min(98, ((v - minP) / (maxP - minP)) * 100));
  const xStop = toPct(z.stop_line), xBuyLo = toPct(z.buy_lo), xBuyHi = toPct(z.buy_hi), xSellLo = toPct(z.sell_lo), xSellHi = toPct(z.sell_hi), xCur = toPct(price);
  const hdTitle = isTomPlan
    ? `📋 明日低吸预案参考（今日T0参考 · 明早自动转入T+1可买）`
    : (z.is_prep ? `🔭 箱体蓄势区间（黄点=现价 ${price.toFixed(2)}）` : `🎯 T+1 今日买入价位尺（黄点=现价 ${price.toFixed(2)}）`);
  const stageTxt = isTomPlan ? "📅 今日预案·明早生效" : pa.zoneLocTxt;
  const buyActiveCls = (!isTomPlan && (canBuyNow || z.is_prep) && pa.zoneLoc === "in-buy") ? "active-zone" : "";
  const stopActiveCls = (!isTomPlan && pa.zoneLoc === "in-stop") ? "active-zone" : "";
  const holdActiveCls = (!isTomPlan && pa.zoneLoc === "in-hold") ? "active-zone" : "";
  const sellActiveCls = (!isTomPlan && pa.zoneLoc === "in-sell") ? "active-zone" : "";
  return `
    <div class="ruler-card" style="padding:8px 10px;margin-bottom:9px;">
      <div class="ruler-hd" style="margin-bottom:4px;">
        <span>${hdTitle}</span>
        <span class="ruler-stage">${esc(stageTxt)}</span>
      </div>
      <div class="ruler-wrap" style="padding:18px 4px 4px 4px;">
        <div class="ruler-dot-lbl" style="left:${xCur}%;">现 ${price.toFixed(2)}</div>
        <div class="ruler-track">
          <div class="ruler-seg" style="left:0%;width:${xStop}%;background:rgba(239,68,68,0.68);border-radius:999px 0 0 999px;"></div>
          <div class="ruler-seg" style="left:${xBuyLo}%;width:${Math.max(2, xBuyHi - xBuyLo)}%;background:${isTomPlan ? 'rgba(34,197,94,0.35)' : 'rgba(34,197,94,0.82)'};"></div>
          <div class="ruler-seg" style="left:${xBuyHi}%;width:${Math.max(0, xSellLo - xBuyHi)}%;background:rgba(59,130,246,0.45);"></div>
          <div class="ruler-seg" style="left:${xSellLo}%;width:${Math.max(2, xSellHi - xSellLo)}%;background:rgba(249,115,22,0.82);"></div>
          <div class="ruler-seg" style="left:${xSellHi}%;width:${Math.max(0, 100 - xSellHi)}%;background:rgba(56,189,248,0.45);border-radius:0 999px 999px 0;"></div>
          <div class="ruler-dot" style="left:${xCur}%;"></div>
        </div>
      </div>
      <div class="ruler-labels" style="margin-top:6px;">
        <div class="rl-item ${stopActiveCls}">
          <div class="k">${z.is_prep ? "🔴 箱底淘汰" : (isTomPlan ? "🔴 明日防针损" : "🔴 防针损(-4.5%)")}</div><div class="v b-bad">&lt; ${z.stop_line.toFixed(2)}</div>
        </div>
        <div class="rl-item ${buyActiveCls}">
          <div class="k">${z.is_prep ? "⚡ 箱顶点火" : (isTomPlan ? "📋 明日绿吸参考" : "🟢 今日低吸(-1.5%)")}</div><div class="v b-good">${z.is_prep ? "≥ " + z.trigger_price.toFixed(2) : z.dip_px.toFixed(2)}</div>
        </div>
        <div class="rl-item ${holdActiveCls}">
          <div class="k">${z.is_prep ? "🔭 箱内观察" : "🎯 卖7半(+3%)"}</div><div class="v b-hi">${z.is_prep ? z.box_floor.toFixed(2) + "~" + z.trigger_price.toFixed(2) : (z.split30_px || z.sell_lo).toFixed(2)}</div>
        </div>
        <div class="rl-item ${sellActiveCls}">
          <div class="k">${z.is_prep ? "🟠 突破目标" : "👑 卖10锁(+6%)"}</div><div class="v b-warn">${z.sell_hi.toFixed(2)}</div>
        </div>
      </div>
    </div>
  `;
}
function buildManualCardHtml(s, pa) {
  const z = pa.z, pt = normalizePoolTypeJs(s.pool_type);
  const shSt = getLiveShBull20();
  const mb = STATE.market_breadth || {};
  const tierLabel = pt === "COIL_PREP" ? "独立蓄势预备池·不进精选" : (isTier1Pool(pt) ? (z.is_t1_watch ? "第一梯队·T+1待低吸守护" : "第一梯队·双半场冠军") : "第二梯队·老王真金活水");
  const whyTxt = s.why_pick || `当前引擎：${ENGINE_CN[pt] || pt}（${tierLabel}），技术分 ${s.focus_score ?? 0}，安全垫「${s.safety_grade || "中安全垫"}」`;
  const riskTxt = s.core_risk || "严守 V15.7 👑卖10 -4.5% 防针止损红线；次日回踩若放巨量砸穿绿区或老王明拉暗砸，立刻撤单不接飞刀";
  const hw = String(s.hit_word || ENGINE_CN[pt] || "").trim();
  const glossTxt = KW_GLOSSARY[hw] || "";
  const glossBanner = glossTxt ? `<div style="background:#141d2e;border:1px dashed #38bdf8;border-radius:8px;padding:7px 9px;margin-bottom:9px;font-size:12px;color:#bae6fd;line-height:1.5;">📘 <b>形态说明：</b>${esc(glossTxt)}</div>` : "";
  const gateBlocked = (!shSt.bull20) || Boolean(mb.is_diverge);
  return `
    <div class="manual-card">
      <div class="manual-hd">
        <span>📖 V15.7 超短 1~3 日实战说明书（${esc(ENGINE_CN[pt] || pt)} · ${tierLabel}）</span>
        <span style="font-size:11px;color:#94a3b8;">20线+3日广度开仓 · 右侧拐头低吸 · 👑卖10防针3日移动止盈</span>
      </div>
      ${glossBanner}
      <div class="manual-grid">
        <div class="m-sec sec-why"><div class="mt b-hi">💡 1. 为什么选它（核心依据）</div>${esc(whyTxt)}</div>
        <div class="m-sec sec-risk"><div class="mt b-bad">⚠️ 2. 先说坏话（最大风险与红线）</div>${esc(riskTxt)}</div>
      </div>
      <div class="t-grid">
        ${z.is_prep ? `
        <div class="t-box t-box-pos">
          <div class="tt b-hi">🔭 预备池观察纪律（默认不推荐买 · 严禁底部做小T）</div>
          • <b>⚡ 点火晋升价</b>：紧盯 20 日箱顶 <b class="b-good">≥ ${z.trigger_price.toFixed(2)} 元</b>，哪天放出 1.65 倍以上成交量站稳箱顶，系统自动晋升为一梯队「📦 箱体倍阳」，次日再按 -1.5% 绿盘低吸！<br>
          • <b>特例轻仓底线</b>：仅当「大盘站20线 + 暖盘 + 老王连续暗吸 + 主线前8」四全齐时，才允许最多 5% 轻观察仓，绝不重仓死耗。
        </div>
        <div class="t-box t-box-rev">
          <div class="tt b-bad">🔴 预备池淘汰红线（彻底粉碎“跌不动”幻想）</div>
          • <b>🔴 箱底死线</b>：20 日箱体下沿 <b class="b-bad">&lt; ${z.box_floor.toFixed(2)} 元</b>，只要收盘跌破说明横盘变破位，系统自动踢出预备池；若有观察仓无条件止损！<br>
          • <b>为什么不做小T</b>：底部横盘日内振幅不足 2.5%，扣掉双边 0.2% 成本后赚少亏多，极易卖飞主升或补仓深套。
        </div>` : `
        <div class="t-box t-box-pos">
          <div class="tt b-good">🟢 绿买区·V15.7买法2（右侧拐头低吸-1.5% · 严禁盲挂死单接飞刀）</div>
          • <b>黄金开盘窗</b>：${z.is_t1_watch ? "<b>今日为T+1待低吸日</b>，" : "次日"}开盘必须落在 <b>-3.0% ~ +1.0%</b> 之间（高开>+1%砸回盲测大亏，直接放弃！），挂单等回踩昨收 <b>-1.5% 绿买区（<span class="b-good">${z.dip_px.toFixed(2)} 元</span>${pt === "LOW_QI" ? `，低灯启可分批挂深绿-2%=${(z.dip20_px || z.dip_px).toFixed(2)}` : ""}）</b>低吸（建议分仓 ${s.final_pos || 25}%）<br>
          • <b>分时过滤</b>：${gateBlocked ? `<b class="b-bad">🚫 当前大盘破20日线或分化绞肉市，自动锁死绿买区禁开新仓！</b>` : `缩量温和回踩企稳才买；若盘中放巨量垂直跳水或老王明拉暗砸，直接撤单！`}
        </div>
        <div class="t-box t-box-rev">
          <div class="tt b-warn">🟠 V15.7 双料王牌卖法（2年实盘扣滑点验证 · 淘汰旧卖6）</div>
          • <b>🔴 防针止损</b>：买入后跌破 <b>-4.5%（<span class="b-bad">${z.stop_line.toFixed(2)}</span>）</b> 或收盘触发提纯红牌差词【雷/落/破】，无条件认错<br>
          • <b>👑 主力默认·卖10（全场收益总冠 · 实盘均益+0.89%/后半+1.00%）</b>：冲+2.5%收+0.5%激活次日保本(+0.2%)；冲+6%锁+5%，见雷落破提前撤，最晚 T+3 尾盘清<br>
          • <b>🎯 高胜率备选·卖7（胜率总冠56.6% · 取代旧卖6）</b>：冲到 <b class="b-good">+3.0%（${(z.split30_px || z.sell_lo).toFixed(2)} 元）</b>先卖半落袋，余半次日保本，见差词/+7%/T+3清！
        </div>`}
      </div>
    </div>
  `;
}
function formatHitSummaryJs(r) {
  const ln = r.lights != null ? `${r.lights}灯亮` : "";
  if (r.hit_summary && String(r.hit_summary).trim()) return String(r.hit_summary).trim();
  const pt = normalizePoolTypeJs(r.pool_type);
  const hc = Number(r.hit_cnt || 0);
  const hw = String(r.hit_word || "").trim();
  const redTags = Array.isArray(r.bad_red_tags) ? r.bad_red_tags : [];
  if (redTags.length) return `⚠️红牌[${redTags.join("/")}] · ${ln}`;
  if (pt === "LOW_QI") return `${hc || 2}个启动(低灯) · ${ln}`;
  if (pt === "DI_TO_QI") return `${hc || 2}个启动+近底 · ${ln}`;
  if (pt === "KW_RES") {
    const cnMap = { "突": "突破", "吸": "低吸", "攻": "加速", "推": "推升" };
    return `${hc || 2}个${cnMap[hw] || hw || "共振"} · ${ln}`;
  }
  if (pt === "DRAGON") return `${hc || 2}图强板 · ${ln}`;
  if (pt === "BOX_BREAK") return `箱体倍阳 · ${ln}`;
  if (pt === "COIL_PREP") return `蓄势待点火 · ${ln}`;
  return `无王牌信号 · ${ln}`;
}

function fmtWanTextPlain(n) {
  if (n === null || n === undefined || isNaN(Number(n))) return "-";
  const v = Number(n), sign = v > 0 ? "+" : (v < 0 ? "-" : ""), absV = Math.abs(v);
  return absV >= 10000 ? `${sign}${(absV / 10000).toFixed(2)}亿` : `${sign}${absV.toFixed(0)}万`;
}

function buildProfilePreviewHtml(s) {
  const code = String(s.code || "").trim();
  const p = s.profile || (getProfCache()[code] && getProfCache()[code].val) || null;
  const ind = (p && p.ind) || s.real_industry || "主板";
  const concepts = (p && Array.isArray(p.concepts)) ? p.concepts : [];
  const briefRaw = (p && (p.main_biz || p.brief)) ? String(p.main_biz || p.brief).replace(/\s+/g, " ").trim() : "";
  const conHtml = concepts.length
    ? concepts.slice(0, 4).map(c => `<span class="prof-con-chip">${esc(c)}</span>`).join("") + (concepts.length > 4 ? `<span style="font-size:10.5px;color:#94a3b8;">+${concepts.length - 4}</span>` : "")
    : `<span style="font-size:10.8px;color:#64748b;">${p ? "暂无细分概念标签" : "概念与公司简介加载中..."}</span>`;
  const briefTxt = briefRaw ? briefRaw : (p ? "点击右侧查看完整板块与企业资料" : "正在实时拉取所属概念与公司简述...");
  return `
    <div class="pd-prof-box">
      <div class="pd-prof-top">
        <div class="pd-prof-tags">
          <span class="prof-ind-chip">板块：${esc(ind)}</span>
          ${conHtml}
        </div>
        <button type="button" class="prof-more-btn" onclick="openProfileModal('${esc(code)}')">📖 板块/概念/简介 ▸</button>
      </div>
      <div class="pd-prof-brief">${esc(briefTxt)}</div>
    </div>
  `;
}

function closeProfileModal() {
  const el = document.getElementById("profileModal");
  if (el) el.classList.remove("show");
}

async function openProfileModal(code) {
  const cStr = String(code || "").trim();
  const s = (STATE.rows || []).find(x => String(x.code).trim() === cStr);
  const name = s ? s.name : cStr;
  const sheet = document.getElementById("profileSheet");
  const modal = document.getElementById("profileModal");
  if (!sheet || !modal) return;
  sheet.innerHTML = `<div class="prof-sh-hd"><div class="prof-sh-title">📖 ${esc(name)}(${esc(cStr)}) · 板块 / 概念 / 公司简介</div><button class="prof-sh-close" onclick="closeProfileModal()">关闭 ✕</button></div><div style="padding:26px;text-align:center;color:#94a3b8;">⏳ 正在拉取完整板块、概念与公司简介...</div>`;
  modal.classList.add("show");
  const p = await fetchStockProfileLive(cStr, false);
  const ind = (p && p.ind) || (s && s.real_industry) || "主板";
  const concepts = (p && Array.isArray(p.concepts)) ? p.concepts : [];
  const conHtml = concepts.length
    ? concepts.map(c => `<span class="prof-con-chip" style="font-size:11.5px;padding:3px 8px;">${esc(c)}</span>`).join("")
    : `<span style="color:#94a3b8;">暂无概念标签数据</span>`;
  const hlHtml = (p && Array.isArray(p.highlights) && p.highlights.length)
    ? `<div class="prof-sec"><div class="prof-sec-t">🔥 核心题材要点</div><div class="prof-sec-body">${p.highlights.map(h => `<div class="prof-hl-item"><b style="color:#facc15;">【${esc(h.t)}】</b>${esc(h.c)}</div>`).join("")}</div></div>`
    : "";
  sheet.innerHTML = `
    <div class="prof-sh-hd">
      <div>
        <div class="prof-sh-title">📖 ${esc(name)}(${esc(cStr)}) · 企业与概念全览</div>
        ${p && p.org_name ? `<div style="font-size:11px;color:#94a3b8;margin-top:2px;">${esc(p.org_name)}${p.province ? " ｜ " + esc(p.province) : ""}</div>` : ""}
      </div>
      <div class="prof-hd-btns" data-html2canvas-ignore="true">
        <button type="button" class="prof-shot-btn" id="btnProfShot" onclick="captureProfileScreenshot('${esc(cStr)}')">📸 截图</button>
        <button class="prof-sh-close" onclick="closeProfileModal()">关闭 ✕</button>
      </div>
    </div>
    <div class="prof-sec">
      <div class="prof-sec-t">🏛️ 所属板块</div>
      <div class="prof-sec-body"><span class="prof-ind-chip" style="font-size:12px;padding:3px 10px;">${esc(ind)}</span></div>
    </div>
    <div class="prof-sec">
      <div class="prof-sec-t">🏷️ 所属概念（共 ${concepts.length} 项）</div>
      <div class="prof-sec-body" style="display:flex;flex-wrap:wrap;gap:6px;">${conHtml}</div>
    </div>
    ${p && p.main_biz ? `<div class="prof-sec"><div class="prof-sec-t">⚙️ 主营业务</div><div class="prof-sec-body">${esc(p.main_biz)}</div></div>` : ""}
    <div class="prof-sec">
      <div class="prof-sec-t">📝 公司简介</div>
      <div class="prof-sec-body">${esc((p && p.brief) ? p.brief : "暂未拉到完整公司简介，可点击下方链接直达查看。")}</div>
    </div>
    ${hlHtml}
    <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;margin-top:10px;">
      <div class="intel-bar" style="margin-top:0;">
        <a class="intel-btn" href="https://stock.ossec.cn/stock/${esc(cStr)}" target="_blank" rel="noopener">🔍 老王个股页</a>
        <a class="intel-btn" href="https://emweb.securities.eastmoney.com/pc_hsf10/pages/index.html?type=web&code=${esc(getEmSecuCode(cStr).split('.').reverse().join(''))}" target="_blank" rel="noopener">🏛️ 东财F10资料</a>
      </div>
      <button class="prof-sh-close" onclick="closeProfileModal()">关闭 ✕</button>
    </div>
  `;
}

function isStockPendingCalc(s) {
  return Boolean(s && (s.need_calc === true || s._need_backend_calc === true));
}

function getLatestLineVal(arr) {
  if (!Array.isArray(arr) || !arr.length) return null;
  for (let i = arr.length - 1; i >= 0; i--) {
    const v = arr[i];
    if (v !== null && v !== undefined && !isNaN(Number(v)) && Number(v) > 0) return Number(v);
  }
  return null;
}

function getStockMaContext(code) {
  const ch = CHARTS_MAP && CHARTS_MAP[String(code || "").trim()];
  if (!ch) return { life: null, brk: null, bbi: null, ma5: null, ma60: null, aboveBbi: null };
  const n = Array.isArray(ch.dates) ? ch.dates.length : 0;
  const lastLife = (n > 0 && ch.life && ch.life[n - 1] != null) ? Number(ch.life[n - 1]) : null;
  const lastBrk = (n > 0 && ch.brk_line && ch.brk_line[n - 1] != null) ? Number(ch.brk_line[n - 1]) : null;
  const bbi = lastLife || lastBrk || getLatestLineVal(ch.life) || getLatestLineVal(ch.brk_line);
  const ma5 = getLatestLineVal(ch.ma5);
  const ma60 = getLatestLineVal(ch.ma60);
  const aboveBbi = lastLife != null ? true : (lastBrk != null ? false : null);
  return { life: lastLife, brk: lastBrk, bbi, ma5, ma60, aboveBbi };
}


function buildV17ExecutionCardHtml(s, pa, h) {
  const z = pa.z;
  const v = s._v17 || classifyV17Stock(s);
  const u = getUnifiedStockVerdictJs(s);
  const useS7 = isV17Sell7();

  if (h) {
    const hd = calcHoldTradeDaysJs(s);
    const stop45 = (h.cost * 0.955).toFixed(2);
    const split30 = (h.cost * 1.030).toFixed(2);
    const tp70 = (h.cost * 1.070).toFixed(2);
    const lock5 = (h.cost * 1.050).toFixed(2);
    const sellTarget = useS7
      ? `🎯 卖7·T+5：冲 <b>${split30}</b>(+3%)卖半 → 余半保本冲 <b>${tp70}</b>(+7%)或T+5清`
      : `👑 卖10·T+5：冲+2.5%抬保本 → 冲+6%锁 <b>${lock5}</b>(+5%)或T+5清`;
    const cls = u.cardCls === "stop" ? "stop" : (u.cardCls === "warn" ? "sell" : "buy");
    return `
      <div class="v17-exec-card ${cls}">
        <div class="v17-exec-hd"><span>🎯 V17.4 持仓卖出执行牌（第 ${hd}/5 交易日）</span><span>成本 ${h.cost.toFixed(2)} ｜ 盈亏 ${h.pnl >= 0 ? "+" : ""}${h.pnl.toFixed(1)}%</span></div>
        <div class="v17-exec-grid">
          <div class="v17-ex-cell"><b class="lbl">⏰ 什么时候卖（与下方诊断100%一致）</b>${u.execSell}</div>
          <div class="v17-ex-cell"><b class="lbl">🎯 目标与止损价</b>${sellTarget} ｜ 红线 <b class="b-bad">${stop45}</b></div>
        </div>
      </div>`;
  }

  const sellWhen = (u.kind === "REJECTED_RULES" || u.kind === "INTRADAY_CANCEL")
    ? `空仓直接划走别手痒！若手里已有旧仓，跌破 <b class="b-bad">${z.stop_line.toFixed(2)}</b> 坚决止损。`
    : (useS7
      ? `买后跌破 <b class="b-bad">${z.stop_line.toFixed(2)}</b>(-4.5%)立刻砍；冲 <b class="b-good">${(z.split30_px || z.sell_lo).toFixed(2)}</b>(+3%)卖半、余半保本冲+7%或 <b>T+5尾盘清</b>。`
      : `买后跌破 <b class="b-bad">${z.stop_line.toFixed(2)}</b>(-4.5%)立刻砍；冲+2.5%抬保本、冲+6%锁+5%，最晚 <b>T+5尾盘清</b>。`);

  const expCls = v.expRmb > 0 ? "b-good" : (v.expRmb < 0 ? "b-bad" : "b-warn");
  const cardCls = u.cardCls === "buy" ? "buy" : (u.cardCls === "stop" ? "stop" : "");
  const hdRight = (u.kind === "INTRADAY_CANCEL") ? "🛑 盘中走弱·买点作废" : ((u.kind === "NEED_LW") ? "⏳ 形态过关·待验老王" : v.tierLabel);
  return `
    <div class="v17-exec-card ${cardCls}">
      <div class="v17-exec-hd">
        <span>🎯 V17.4 买卖点执行牌（本金 ${fmtRmbShort(USER_CAPITAL)}）</span>
        <span>${esc(hdRight)} · 历史胜率 ${v.histWin}%</span>
      </div>
      <div class="v17-exec-grid">
        <div class="v17-ex-cell"><b class="lbl">🟢 什么时候买 · 买多少</b>${u.execBuy}</div>
        <div class="v17-ex-cell"><b class="lbl">🟠 什么时候卖（对称T+5）</b>${sellWhen}</div>
      </div>
      <div class="v17-rmb-strip">
        <div class="v17-rmb-chip"><div class="k">${v.isTrial ? "试算仓位(禁买)" : "建议投入/股数"}</div><div class="v b-hi">${fmtRmbShort(v.budgetRmb)}${v.shares > 0 ? `<br><span style="font-size:10px;color:#cbd5e1;">${v.shares.toLocaleString()}股</span>` : ""}</div></div>
        <div class="v17-rmb-chip"><div class="k">🟢 达标预计能挣</div><div class="v b-good">${fmtRmbShort(v.winLoRmb, true)}~${fmtRmbShort(v.winHiRmb, true)}</div></div>
        <div class="v17-rmb-chip"><div class="k">🔴 止损最多亏损</div><div class="v b-bad">${fmtRmbShort(v.stopLossRmb, true)}</div></div>
        <div class="v17-rmb-chip"><div class="k">📊 2年历史期望/笔</div><div class="v ${expCls}">${fmtRmbShort(v.expRmb, true)}<br><span style="font-size:10px;color:#94a3b8;">(${v.evPct >= 0 ? "+" : ""}${v.evPct}%)</span></div></div>
      </div>
    </div>
  `;
}

function buildPlainDiagnosisHtml(s, pa, hf, h) {
  const z = pa.z;
  const pt = normalizePoolTypeJs(s.pool_type);
  const code = String(s.code || "").trim();
  const shSt = getLiveShBull20();
  const mb = STATE.market_breadth || {};
  const scis = getMarketScissorState();
  const price = Number(s.price || 0);
  const chg = Number(s.change_pct || 0);
  const hsl = Number(s.hsl || 0);
  const lights = Number(s.lights || 0);
  const winner = s.winner != null ? Number(s.winner) : null;
  const scr = s.scr != null ? Number(s.scr) : null;
  const bs = s.bot_support != null ? Number(s.bot_support) : null;
  const pos250 = s.pos_250 != null ? Number(s.pos_250) : null;
  const g60 = s.gain60 != null ? Number(s.gain60) : null;
  const boxAmp = s.box_amp20 != null ? Number(s.box_amp20) : null;
  const vwapHold = (s.vwap_hold !== false);
  const liveVwap = Number(s.live_vwap || s.vwap || 0);
  const isLoss = Boolean(s.is_loss);
  const annHit = Boolean(s._annMine && s._annMine.hit);
  const annPos = Boolean(s._annMine && s._annMine.pos);
  const redTags = Array.isArray(s.bad_red_tags) ? s.bad_red_tags : [];
  const yelTags = Array.isArray(s.bad_yellow_tags) ? s.bad_yellow_tags : [];
  const prevZt = isPrevLimitUp(s);
  const anomRisk = calcAnomalyRisk(s);
  const ma = getStockMaContext(code);
  const rankSc = Number(s.rank_score ?? s.focus_score ?? 0);
  const scoreCls = rankSc >= 78 ? "hi" : (rankSc >= 58 ? "mid" : "low");
  const isElite = V156_ELITE_POOLS.includes(pt);
  const hw = String(s.hit_word || "").trim();

  // 待后台计算状态：极简明牌提示
  if (isStockPendingCalc(s) && !h) {
    const inBatch = Array.isArray(MODAL_NAV_CODES) && MODAL_NAV_CODES.length > 1 && MODAL_NAV_CODES.includes(code);
    const actCall = inBatch ? `smartRefreshOrCalcModal('${esc(code)}', true)` : `triggerSingleStockRecalc('${esc(code)}','${esc(s.name)}')`;
    return `
      <div class="ht-card">
        <div class="ht-top">
          <div class="ht-score"><div class="n" style="font-size:15px;color:#7dd3fc;">待算</div><div class="l">已加清单</div></div>
          <div class="ht-head-main">
            <div class="ht-verdict">⏳ 刚加进来，还没跑日K模型</div>
            <div class="ht-meta-row"><span>现价 ${price.toFixed(2)} (${chg >= 0 ? "+" : ""}${chg.toFixed(2)}%) · 换手 ${hsl.toFixed(1)}%</span><button type="button" class="prof-more-btn" onclick="openProfileModal('${esc(code)}')">简介 ▸</button></div>
          </div>
        </div>
        <div class="ht-lines">
          <div class="ht-line"><span class="ht-lbl todo">操作</span>下方实时分时已经能看了；点上面橙色「<b>🧮 开始计算</b>」就会把日K四联图、评分和买卖价一次性算出来。</div>
        </div>
        <div style="margin-top:8px;"><button type="button" class="btn btn-amber" onclick="${actCall}">🧮 立即计算四联图与评分</button></div>
      </div>
    `;
  }

  // 老王明暗盘真话提炼（全屏只在这里讲一遍！）
  const rawAmt = Number(s.raw_amt_wan || s.amt_wan || 0);
  const mpW = parseToWan(s.lw_mingpan), apW = parseToWan(s.lw_anpan);
  const hasLw = !isNaN(mpW) || !isNaN(apW);
  const mp = hasLw ? (isNaN(mpW) ? 0 : mpW) : 0;
  const ap = hasLw ? (isNaN(apW) ? 0 : apW) : 0;
  const tot = mp + ap;
  const totPct = rawAmt > 0 ? (tot / rawAmt * 100.0) : null;
  const lwTrap = hasLw && mp > 0 && ap < 0;
  const lwBothIn = hasLw && mp > 0 && ap > 0;
  const lwHiddenIn = hasLw && ap > 0 && mp <= 0 && (tot >= 0 || ap >= Math.abs(mp) * 0.55);
  const lwBadOut = hasLw && !lwTrap && !lwBothIn && !lwHiddenIn && tot < 0;
  const mpTxt = fmtWanTextPlain(mp), apTxt = fmtWanTextPlain(ap), totTxt = fmtWanTextPlain(tot);

  const newsSwanHit = Boolean(s._newsAlert && s._newsAlert.kind === 'black_swan');
  const newsCatHit = Boolean(s._newsAlert && s._newsAlert.kind === 'catalyst');
  const hasFatalRisk = Boolean(s.has_fatal_risk || redTags.length > 0 || pa.liveFuse || lwTrap || annHit || newsSwanHit);
  const mktBlocked = (!shSt.bull20) || Boolean(mb.is_diverge);
  const openOk = !(z.is_t1_watch && (pa.state === "T1_HIGH_OPEN" || pa.state === "T1_NUKE_SKIP"));
  const nowBj = getBjPartsNow();
  const mmddNum = parseInt(nowBj.dateStr.slice(5, 7) + nowBj.dateStr.slice(8, 10), 10);
  const isReportDangerSeason = (mmddNum >= 115 && mmddNum <= 131) || (mmddNum >= 401 && mmddNum <= 430);
  const lossIsSevere = isLoss && (isReportDangerSeason || (price > 0 && price < 4.0));

  // ==================== 1) 现状大白话（看真实均线/位置/筹码说话，绝不写空话） ====================
  const trendParts = [];
  if (ma.bbi != null && price > 0) {
    if (price < ma.bbi * 0.998) {
      const gapB = ((ma.bbi - price) / price * 100).toFixed(1);
      trendParts.push(`现价 <b>${price.toFixed(2)}</b> 压在生命线(<b>${ma.bbi.toFixed(2)}</b>，高出+${gapB}%)下方${ma.ma60 && price < ma.ma60 ? `，头上还有60日线(${ma.ma60.toFixed(2)})压着` : ""}`);
    } else {
      trendParts.push(`现价 <b>${price.toFixed(2)}</b> 站稳生命线(<b>${ma.bbi.toFixed(2)}</b>)上方${ma.ma60 ? (price >= ma.ma60 ? `，60日线(${ma.ma60.toFixed(2)})也在脚下托着` : `，但上方60日线(${ma.ma60.toFixed(2)})有压力`) : ""}`);
    }
  } else if (price > 0) {
    trendParts.push(`现价 <b>${price.toFixed(2)}</b>（今日 ${chg >= 0 ? "+" : ""}${chg.toFixed(2)}%，换手 ${hsl.toFixed(1)}%）`);
  }

  if (pt === "LOW_QI") trendParts.push(`底部刚点火起涨（低位锁筹，还没拉高）`);
  else if (pt === "DI_TO_QI") trendParts.push(`前几天探明底部后今天资金接力拉起`);
  else if (pt === "BOX_BREAK") trendParts.push(`磨了20天箱体刚放倍量冲出箱顶`);
  else if (pt === "KW_RES" && hw === "突") trendParts.push(`放量主动突破压力位`);
  else if (pt === "KW_RES" && hw === "吸") trendParts.push(`多头趋势里缩量回踩吸筹`);
  else if (pt === "COIL_PREP") trendParts.push(`20日振幅压到${boxAmp != null ? boxAmp.toFixed(1) + "%" : "很窄"}，还在箱体里磨底憋招`);
  else if (pt === "DRAGON") trendParts.push(`低位强势涨停领涨，弹性大但分歧也大`);
  else if (prevZt) trendParts.push(`昨天刚封涨停，今天${chg >= 0 ? `水上 +${chg.toFixed(1)}% 换手` : `跌到水下 ${chg.toFixed(1)}%`}`);

  if (winner != null) {
    if (winner <= 25) trendParts.push(`套牢盘很重（当前仅 <b>${Math.round(winner)}%</b> 的人赚钱，一反弹就容易遇到解套砸盘）`);
    else if (winner >= 88 && g60 != null && g60 >= 35) trendParts.push(`获利盘极厚（<b>${Math.round(winner)}%</b> 人赚钱、60天已涨 +${g60.toFixed(0)}%，随时防兑现砸盘）`);
    else if (scr != null && scr <= 14.5) trendParts.push(`筹码锁得很集中（筹峰 ${scr.toFixed(1)}${bs != null && bs >= 25 ? `，下方 ${Math.round(bs)}% 底峰托底` : ""}）`);
  } else if (scr != null) {
    trendParts.push(scr <= 14.5 ? `筹码集中（筹峰 ${scr.toFixed(1)}）` : `筹码偏散（筹峰 ${scr.toFixed(1)}）`);
  }

  if (lights <= 3 && pt !== "LOW_QI" && pt !== "DI_TO_QI") {
    trendParts.push(`6项强弱指标才亮 <b>${lights}</b> 盏灯，整体还没转强`);
  } else if (lights >= 5) {
    trendParts.push(`6项指标亮 <b>${lights}</b> 盏灯，多头占优`);
  }
  const lineTrend = trendParts.join("；") + "。";

  // ==================== 2) 钱在干嘛（老王 + 分时承接 + 板块/公告雷，合在一条绝不啰嗦） ====================
  const moneyParts = [];
  if (lwBothIn) moneyParts.push(`老王明盘 <b>${mpTxt}</b>、暗盘 <b>${apTxt}</b>，主力明暗都在真金买${totPct != null ? `（占成交 ${totPct.toFixed(1)}%）` : ""}`);
  else if (lwHiddenIn) moneyParts.push(`老王明盘 ${mpTxt} 洗盘、暗盘 <b>${apTxt}</b> 在偷偷吸筹`);
  else if (lwTrap) moneyParts.push(`<b class="b-bad">⚠️ 老王明拉暗砸！明盘 ${mpTxt} 诱多拉升，暗盘 ${apTxt} 偷偷出货</b>`);
  else if (lwBadOut) moneyParts.push(`老王资金净流出 <b>${totTxt}</b>（明 ${mpTxt} / 暗 ${apTxt}），大资金在撤`);
  else if (hasLw) moneyParts.push(`老王资金偏平（明 ${mpTxt} / 暗 ${apTxt}），主力态度不明确`);
  else moneyParts.push(`老王明暗盘还没查（真想买前点上面「<b>💰 验老王</b>」看一眼，防主力偷跑）`);

  if (s._wash) {
    const w = s._wash;
    moneyParts.push(`今天分时净流 ${w.netFlowPct >= 0 ? "+" : ""}${w.netFlowPct.toFixed(0)}%（${w.belowVwapMins > 0 ? `压均价下方${w.belowVwapMins}分` : "站稳分时均价"}，跌/涨量比 ${w.volRatioDnUp.toFixed(2)}）`);
  } else if (liveVwap > 0) {
    moneyParts.push(`盘中${vwapHold ? `站稳分时均价 ${liveVwap.toFixed(2)}` : `压在分时均价 ${liveVwap.toFixed(2)} 下方`}`);
  }
  if (hf.secStatus === "top") moneyParts.push(`踩在主线流入板块【${esc(hf.secName)}】`);
  else if (hf.secStatus === "bot") moneyParts.push(`所属板块【${esc(hf.secName)}】正在大额失血`);
  if (annHit) moneyParts.push(`<b class="b-bad">近15天有踩雷公告【${esc(s._annMine.kw)}】</b>`);
  else if (annPos) moneyParts.push(`近15天有正面公告【${esc(s._annMine.kw)}】`);
  if (newsSwanHit) moneyParts.push(`<b class="b-bad">🦢 7×24突发黑天鹅【${esc(s._newsAlert.kw || "利空")}】：${esc(s._newsAlert.title || "")}</b>`);
  else if (newsCatHit) moneyParts.push(`<b class="b-good">🔥 7×24突发催化【${esc(s._newsAlert.kw || "利好")}】：${esc(s._newsAlert.title || "")}</b>`);
  if (redTags.length) moneyParts.push(`<b class="b-bad">盘面已亮红牌：${esc(formatRedTagDetailJs(s))}</b>`);
  if (anomRisk.level === "high") moneyParts.push(`<b class="b-bad">逼近主板异动监管线（3日${anomRisk.g3 > 0 ? "+" : ""}${anomRisk.g3}%）</b>`);
  const lineMoney = moneyParts.join("；") + "。";

  // ==================== 3) 最终裁决（100%读取统一裁决引擎，彻底杜绝上下卡片打架！） ====================
  const u = getUnifiedStockVerdictJs(s);
  const cardCls = u.cardCls;
  const verdictTitle = u.title;
  const actionText = u.action;
  const showRuler = u.showRuler;
  let priceChipsHtml = "";
  let failDetailBoxHtml = "";

  if (h) {
    const stop45 = h.cost * 0.955, bePx = h.effBreakeven || (h.cost * 1.002), split30 = h.cost * 1.030, lock5 = h.cost * 1.050;
    priceChipsHtml = `
      <div class="ht-price-row">
        <div class="ht-px-chip"><div class="k">🔴 防针止损(-4.5%)</div><div class="v b-bad">${stop45.toFixed(2)}</div></div>
        <div class="ht-px-chip"><div class="k">${h.halfSold ? "🛡️ 剩半保本" : "🛡️ 卖10保本"}</div><div class="v b-hi">${bePx.toFixed(2)}</div></div>
        <div class="ht-px-chip"><div class="k">🎯 卖7半(+3%)</div><div class="v b-good">${split30.toFixed(2)}</div></div>
        <div class="ht-px-chip"><div class="k">👑 卖10锁(+5%)</div><div class="v b-warn">${lock5.toFixed(2)}</div></div>
      </div>`;
  } else if (u.kind === "BUY_NOW" || u.kind === "WAIT_DIP_T1" || u.kind === "LOCKED_GOOD" || u.kind === "WAIT_T0") {
    priceChipsHtml = `
      <div class="ht-price-row">
        <div class="ht-px-chip"><div class="k">${z.is_t1_watch ? "🟢 绿吸位(-1.5%)" : "📋 明日绿吸参考"}</div><div class="v b-good">${z.dip_px.toFixed(2)}</div></div>
        <div class="ht-px-chip"><div class="k">🔴 防针止损(-4.5%)</div><div class="v b-bad">${z.stop_line.toFixed(2)}</div></div>
        <div class="ht-px-chip"><div class="k">🎯 卖7半(+3%)</div><div class="v b-hi">${(z.split30_px || z.sell_lo).toFixed(2)}</div></div>
        <div class="ht-px-chip"><div class="k">👑 卖10锁(+6%)</div><div class="v b-warn">${z.sell_hi.toFixed(2)}</div></div>
      </div>`;
  }

  if (!h && u.failDetailHtml && (u.kind === "REJECTED_RULES" || u.kind === "INTRADAY_CANCEL" || u.kind === "NEED_LW" || u.kind === "LOCKED_GOOD")) {
    const isWaitBox = (u.kind === "NEED_LW" || u.kind === "LOCKED_GOOD");
    const boxTitle = u.kind === "NEED_LW" ? "⏳ 暂存预备/待清池原因" : (u.kind === "LOCKED_GOOD" ? "⏳ 今日红锁原因（股票本身合格）" : (u.kind === "INTRADAY_CANCEL" ? "🛑 盘中买点取消明细（实时风控）" : "❌ 具体不符合条件明细（逐条列明）"));
    failDetailBoxHtml = `<div class="modal-fail-box ${isWaitBox ? 'wait' : ''}"><b class="fh">${boxTitle}</b>${u.failDetailHtml}</div>`;
  }

  // 精炼一行红绿标签（最多4个，一眼扫完关键加减分）
  const pills = [];
  if (HIGH_WIN_MODE && s.hw_rank === 1) pills.push(`<span class="ht-tag good">🥇 高胜率首选(最优先买)</span>`);
  else if (HIGH_WIN_MODE && s.hw_rank === 2) pills.push(`<span class="ht-tag good">🥈 高胜率次选</span>`);
  else if (HIGH_WIN_MODE && !h && !s._hwPass) pills.push(`<span class="ht-tag warn">🛡️ 高胜率过滤: ${esc(s._hwReason || "跳过")}</span>`);
  if (isElite) pills.push(`<span class="ht-tag good">✅ ${esc(ENGINE_CN[pt] || pt)}</span>`);
  if (lwBothIn) pills.push(`<span class="ht-tag good">💰 老王双入</span>`);
  else if (lwHiddenIn) pills.push(`<span class="ht-tag good">💰 暗盘吸筹</span>`);
  else if (lwTrap) pills.push(`<span class="ht-tag bad">⚠️ 诱多出货</span>`);
  if (hf.secStatus === "top") pills.push(`<span class="ht-tag good">🔥 主线板块</span>`);
  else if (hf.secStatus === "bot") pills.push(`<span class="ht-tag bad">⚠️ 失血板块</span>`);
  if (redTags.length) pills.push(`<span class="ht-tag bad">🚨 红牌[${esc(redTags.join("/"))}]</span>`);
  if (isLoss) pills.push(`<span class="ht-tag warn">⚠️ 业绩亏损</span>`);
  if (newsSwanHit) pills.push(`<span class="ht-tag bad">🦢 突发黑天鹅</span>`);
  else if (newsCatHit) pills.push(`<span class="ht-tag good">🔥 突发催化</span>`);
  if (annHit) pills.push(`<span class="ht-tag bad">💣 公告雷</span>`);
  if (anomRisk.level !== "none") pills.push(`<span class="ht-tag warn">⚠️ 异动偏陡</span>`);

  const prof = s.profile || (getProfCache()[code] && getProfCache()[code].val) || null;
  const indStr = (prof && prof.ind) || s.real_industry || "主板";
  const topConcepts = (prof && Array.isArray(prof.concepts)) ? prof.concepts.slice(0, 3).join(" · ") : "";

  let leftScoreCls = scoreCls, leftScoreNum = String(rankSc), leftScoreLbl = "综合分";
  if (h) {
    leftScoreCls = h.pnl >= 0 ? "pnl-up" : "pnl-dn";
    leftScoreNum = `${h.pnl >= 0 ? "+" : ""}${h.pnl.toFixed(1)}%`;
    leftScoreLbl = "持仓盈亏";
  } else if (z.is_t1_watch) {
    leftScoreCls = "t1-lock";
    leftScoreNum = String(getT1FrozenScoreJs(s));
    leftScoreLbl = "昨战力分";
  } else if (pt === "COIL_PREP") {
    const distP = (price > 0 && z.trigger_price > 0) ? ((z.trigger_price - price) / price * 100).toFixed(1) : "-";
    leftScoreCls = "";
    leftScoreNum = distP === "-" ? "预备" : `+${distP}%`;
    leftScoreLbl = "距突破";
  }
  return `
    ${buildV17ExecutionCardHtml(s, pa, h)}
    <div class="ht-card ${cardCls}">
      <div class="ht-top">
        <div class="ht-score ${leftScoreCls}"><div class="n">${leftScoreNum}</div><div class="l">${leftScoreLbl}</div></div>
        <div class="ht-head-main">
          <div class="ht-verdict">${verdictTitle}</div>
          <div class="ht-meta-row" id="csProfileBar_${esc(code)}">
            <span class="prof-ind-chip">${esc(indStr)}</span>
            ${topConcepts ? `<span>${esc(topConcepts)}</span>` : ""}
            <button type="button" class="prof-more-btn" data-html2canvas-ignore="true" onclick="openProfileModal('${esc(code)}')">📖 概念/简介 ▸</button>
          </div>
        </div>
      </div>
      <div class="ht-lines">
        <div class="ht-line"><span class="ht-lbl">现状</span>${lineTrend}</div>
        <div class="ht-line"><span class="ht-lbl money">资金</span>${lineMoney}</div>
        <div class="ht-line act ${cardCls}"><span class="ht-lbl todo">怎么办</span>${actionText}</div>
      </div>
      ${priceChipsHtml}
      ${failDetailBoxHtml}
      ${pills.length ? `<div class="ht-tags-row">${pills.slice(0, 5).join("")}</div>` : ""}
      ${h ? buildCondOrderScriptHtml(s, h, z) : ""}
    </div>
    ${showRuler ? buildPriceRulerHtml(s, pa) : ""}
  `;
}
function buildUnifiedDetailFoldHtml(s, foldWasOpen=false) {
  const ctx = getLiveTimeContext();
  const pa = s._pa || evaluatePriceAction(s, ctx);
  const z = pa.z;
  const hf = s._hub || evaluateHubFactor(s, getActiveHub());
  const h = s._hold || evaluateHoldingAlert(s, pa);
  const code = String(s.code).trim();
  const vwapHold = (s.vwap_hold !== false);
  const safetyGrade = s.safety_grade || "中安全垫";
  const liveVwap = Number(s.live_vwap || s.vwap || 0);
  const rawAmt = Number(s.raw_amt_wan || s.amt_wan || 0);
  const mpW = parseToWan(s.lw_mingpan), apW = parseToWan(s.lw_anpan);
  const hasLw = !isNaN(mpW) || !isNaN(apW);
  const mp = hasLw ? (isNaN(mpW) ? 0 : mpW) : 0, ap = hasLw ? (isNaN(apW) ? 0 : apW) : 0, tot = mp + ap;
  const apPct = rawAmt > 0 ? (ap / rawAmt * 100) : 0, totPct = rawAmt > 0 ? (tot / rawAmt * 100) : 0;
  let lwBadge = "待抓取", lwShort = "点上方「单票验老王」核实主力真金";
  if (hasLw) {
    if (mp > 0 && ap > 0) { lwBadge = `<span class="b-good">明暗双入(占${totPct.toFixed(1)}%)</span>`; lwShort = "主力真金做多，资金质量过关。"; }
    else if (ap > 0 && mp <= 0) { lwBadge = tot >= 0 ? `<span class="b-good">真明砸暗吸(${apPct.toFixed(1)}%)</span>` : `<span class="b-hi">暗盘承接(${apPct.toFixed(1)}%)</span>`; lwShort = "明盘洗盘、暗盘吃货承接。"; }
    else if (mp > 0 && ap < 0) { lwBadge = `<span class="b-bad">明拉暗砸陷阱！</span>`; lwShort = "明盘诱多、暗盘偷偷派发，坚决不碰！"; }
    else { lwBadge = `<span class="b-bad">双线净流出</span>`; lwShort = "大资金持续流出，谨慎观望。"; }
  }
  const realInd = s.real_industry || "识别中...";
  const hubDeltaTxt = hf.delta > 0 ? `<span class="b-good">中枢/公告 +${hf.delta}</span>` : (hf.delta < 0 ? `<span class="b-bad">中枢/公告 ${hf.delta}</span>` : "中性 0分");
  const hubSubTxt = hf.desc ? esc(hf.desc) : (getActiveHub() ? "所属行业未进入前8主线或倒数5失血。" : "去老王行情页同步中枢后自动判定主线/失血/美股/热榜。");
  const peTxt = s.pe_ttm != null ? (Number(s.pe_ttm) < 0 ? `<span class="b-bad">亏损(${s.pe_ttm})</span>` : `${s.pe_ttm}`) : "-";
  const pbTxt = s.pb != null && Number(s.pb) > 0 ? `${s.pb}` : "-";
  const emNoticeUrl = `https://data.eastmoney.com/notices/stock/${code}.html`;
  const cninfoUrl = `https://www.cninfo.com.cn/new/fulltextSearch?notautosubmit=&keyWord=${code}`;
  const gubaUrl = `https://guba.eastmoney.com/list,${code}.html`;
  let actionCardHtml = "";
  if (h) {
    const uFold = getUnifiedStockVerdictJs(s);
    const actCls = uFold.cardCls === "stop" ? "hold-danger" : (uFold.cardCls === "warn" ? "hold-profit" : "");
    const stop45 = h.cost * 0.955, bePx = h.effBreakeven || (h.cost * 1.002), lock5Px = h.cost * 1.050;
    const effFloor = h.peakPnl >= 6.0 ? lock5Px : (h.peakPnl >= 2.5 ? bePx : stop45);
    const floorLbl = h.peakPnl >= 6.0 ? "锁+5%移动线" : (h.peakPnl >= 2.5 ? "保本底线" : "-4.5%防针损");
    actionCardHtml = `
      <div class="act-card ${actCls}">
        <div class="act-hd">
          <span>💼 持仓守护 ｜ 成本 ${h.cost.toFixed(2)} (<b class="${h.pnl >= 0 ? 'b-bad' : 'b-good'}">${h.pnl >= 0 ? '+' : ''}${h.pnl.toFixed(2)}%</b>)</span>
          <button class="btn-mini btn-hold has-pos" onclick="openHoldModal('${esc(code)}')">改成本/清仓</button>
        </div>
        <ul class="act-steps">
          <li><b>当下统一指令：</b>${uFold.execSell}</li>
          <li><b>当前有效防守位：</b>${floorLbl} <b class="b-bad">${effFloor.toFixed(2)}</b> ｜ -4.5%硬止损 <b>${stop45.toFixed(2)}</b> ｜ 保本 <b>${bePx.toFixed(2)}</b> ｜ 锁+5%线 <b>${lock5Px.toFixed(2)}</b></li>
        </ul>
      </div>
    `;
  }
  return `
    <details id="csFoldDetail" class="fold-box" data-html2canvas-ignore="true" ${foldWasOpen ? "open" : ""}>
      <summary><span>📂 展开详细筹码资金 / 官方公告直达</span><span style="font-size:11px;color:#64748b;">点击展开/收起 ▾</span></summary>
      <div class="fold-body">
        ${actionCardHtml}
        <div class="intel-grid">
          <div class="ig-card">
            <div class="ig-t"><span>📡 板块主线与公告</span><span>${hubDeltaTxt}</span></div>
            <div class="ig-main">行业：<b>${esc(realInd)}</b></div>
            <div class="ig-sub">${hubSubTxt}</div>
          </div>
          <div class="ig-card">
            <div class="ig-t"><span>💰 老王明暗盘</span><span>${lwBadge}</span></div>
            <div class="ig-main">明 ${fmtWanOrYi(s.lw_mingpan)} ｜ 暗 ${fmtWanOrYi(s.lw_anpan)}</div>
            <div class="ig-sub">${lwShort}</div>
          </div>
          <div class="ig-card">
            <div class="ig-t"><span>🛡️ 筹码与基本面</span><span>${esc(safetyGrade)}</span></div>
            <div class="ig-main">PE ${peTxt} / PB <b>${pbTxt}</b> ｜ 筹峰 <b>${s.scr ?? "-"}</b></div>
            <div class="ig-sub">底峰 <b>${s.bot_support ?? "-"}%</b> · 20日箱幅 <b>${s.box_amp20 ?? "-"}%</b> · 60日涨 <b>${s.gain60 ?? "-"}%</b></div>
          </div>
          <div class="ig-card">
            <div class="ig-t"><span>⚡ 分时与超额</span><span>${s.lights ?? "-"} / 6 灯</span></div>
            <div class="ig-main">分时均价 <b>${liveVwap > 0 ? liveVwap.toFixed(2) : "-"}</b>（${vwapHold ? "<span class='b-good'>均线上</span>" : "<span class='b-bad'>均线下</span>"}）</div>
            <div class="ig-sub">独立超额 <b>${fmtSigned(s.alpha_id, "%")}</b> · 250日分位 <b>${s.pos_250 ?? "-"}%</b></div>
          </div>
        </div>
        ${(Array.isArray(s._newsList) && s._newsList.length) ? `<div class="nr-modal-box"><div style="font-weight:800;color:#facc15;margin-bottom:4px;">📰 7×24 关联突发快讯（共${s._newsList.length}条）</div>${s._newsList.slice(0, 4).map(ni => `<div class="nr-modal-item"><b class="${ni.kind === 'black_swan' ? 'b-bad' : 'b-good'}">${esc(ni.badge)}</b> <span style="color:#94a3b8;font-size:10.8px;">(${esc(ni.source)} ${esc(ni.time_hm)})</span><br>${esc(ni.text || ni.title)}</div>`).join("")}</div>` : ""}
        <div class="intel-bar">
          <a class="intel-btn" href="${emNoticeUrl}" target="_blank" rel="noopener">📄 东财最新公告</a>
          <a class="intel-btn" href="${cninfoUrl}" target="_blank" rel="noopener">🏛️ 巨潮官方公告</a>
          <a class="intel-btn" href="${gubaUrl}" target="_blank" rel="noopener">💬 股吧/F10排雷</a>
          <button type="button" class="intel-btn" onclick="smartRefreshOrCalcModal('${esc(code)}', true)">☁️ 强制云端重算日K</button>
        </div>
      </div>
    </details>
  `;
}

async function smartRefreshOrCalcModal(code, forceCloud=false) {
  const cStr = String(code || "").trim();
  if (!cStr) return;
  const s = (STATE.rows || []).find(x => String(x.code).trim() === cStr);
  if (forceCloud) {
    return await triggerSingleStockRecalc(cStr, s ? s.name : cStr);
  }
  // V16.0 默认 0.2 秒手机本地增量秒算（拉现价 + 当日分时 + 本地拼接历史日K重算四联图）！
  const t0 = Date.now();
  showGlobalRefresh(`⚡ 正在手机本地秒算 ${s ? s.name : cStr} 现价、分时与四联图...`, "fast", 0, false);
  const [qtMap, fsData] = await Promise.all([
    fetchQtBatchPromise([cStr]),
    fetchIntradayMinuteData(cStr, true),
  ]);
  const q = qtMap[cStr];
  if (s && q && q.price > 0) {
    s.price = q.price; s.prev_close = q.prev; s.day_open = q.open; s.day_high = q.high; s.day_low = q.low;
    s.change_pct = q.chg; s.hsl = q.hsl;
    if (q.amtWan > 0) { s.raw_amt_wan = q.amtWan; s.amt_wan = q.amtWan; }
  }
  const localOk = await runLocalFourChartsForCode(cStr, { forceHist: false, skipRender: false });
  if (OPEN_CHART_CODE === cStr && s && fsData) {
    renderIntradaySection(s, fsData);
  }
  const costMs = Date.now() - t0;
  if (localOk) {
    showGlobalRefresh(`✅ ${s ? s.name : cStr} 本地增量刷新完成（${(costMs / 1000).toFixed(2)}秒 · 四联图/分时/评分均已最新）`, "done", 3200, false);
  } else {
    showGlobalRefresh(`⚠️ 本地拉取历史K线超时，可展开底部点「☁️ 强制云端重算日K」`, "err", 4500, false);
  }
}

let H2C_PROMISE = null;
function loadHtml2Canvas() {
  if (window.html2canvas) return Promise.resolve(window.html2canvas);
  if (H2C_PROMISE) return H2C_PROMISE;
  const urls = [
    "https://registry.npmmirror.com/html2canvas/1.4.1/files/dist/html2canvas.min.js",
    "https://cdn.staticfile.net/html2canvas/1.4.1/html2canvas.min.js",
    "https://cdn.jsdelivr.net/npm/html2canvas@1.4.1/dist/html2canvas.min.js",
  ];
  H2C_PROMISE = new Promise((resolve, reject) => {
    let idx = 0;
    const tryNext = () => {
      if (window.html2canvas) return resolve(window.html2canvas);
      if (idx >= urls.length) { H2C_PROMISE = null; return reject(new Error("截图组件加载失败，请检查手机网络后重试")); }
      const sc = document.createElement("script");
      sc.src = urls[idx++];
      sc.onload = () => window.html2canvas ? resolve(window.html2canvas) : tryNext();
      sc.onerror = tryNext;
      document.head.appendChild(sc);
    };
    tryNext();
  });
  return H2C_PROMISE;
}

function closeShotModal() {
  const el = document.getElementById("shotModal");
  if (el) el.classList.remove("show");
}

async function captureDomScreenshot(targetEl, opts={}) {
  if (!targetEl) return;
  const btn = opts.btnId ? document.getElementById(opts.btnId) : null;
  const origTxt = btn ? btn.textContent : "";
  if (btn) { btn.disabled = true; btn.textContent = "⏳ 生成中..."; }
  showGlobalRefresh(opts.loadingMsg || "📸 正在合成高清完整长图...", "fast", 0, false);
  const scrollEl = opts.scrollEl || null;
  const prevScroll = scrollEl ? scrollEl.scrollTop : window.scrollY;
  try {
    const h2c = await loadHtml2Canvas();
    if (scrollEl) scrollEl.scrollTop = 0;
    else if (opts.resetWindowScroll) window.scrollTo(0, 0);
    targetEl.classList.add("capturing-shot");
    await new Promise(r => setTimeout(r, 90));
    const expandTbl = Boolean(opts.expandTable);
    let capW = targetEl.scrollWidth;
    if (expandTbl) {
      targetEl.querySelectorAll("table").forEach(tb => {
        if (tb.scrollWidth + 32 > capW) capW = tb.scrollWidth + 32;
      });
    }
    const canvas = await h2c(targetEl, {
      backgroundColor: opts.bgColor || "#090d16",
      scale: Math.min(window.devicePixelRatio || 2, 2),
      useCORS: true,
      allowTaint: true,
      logging: false,
      scrollX: 0,
      scrollY: 0,
      width: capW,
      height: opts.expandHeight ? Math.max(targetEl.scrollHeight, targetEl.offsetHeight) : targetEl.scrollHeight,
      windowWidth: Math.max(document.documentElement.clientWidth, capW + 24),
      windowHeight: Math.max(document.documentElement.clientHeight, targetEl.scrollHeight + 80),
      onclone: (clonedDoc) => {
        const cEl = targetEl.id ? clonedDoc.getElementById(targetEl.id) : null;
        if (cEl) {
          cEl.style.maxHeight = "none";
          cEl.style.overflow = "visible";
          if (expandTbl) {
            cEl.style.width = capW + "px";
            cEl.style.maxWidth = "none";
            cEl.querySelectorAll(".table-box").forEach(tb => { tb.style.overflow = "visible"; tb.style.width = "auto"; });
            cEl.querySelectorAll("td:first-child, th:first-child").forEach(cell => { cell.style.position = "static"; cell.style.boxShadow = "none"; });
          }
        }
      }
    });
    const dataUrl = canvas.toDataURL("image/png");
    const fname = opts.fname || `V15.8截图_${getBjPartsNow().dateStr}.png`;
    try {
      const a = document.createElement("a");
      a.href = dataUrl;
      a.download = fname;
      document.body.appendChild(a);
      a.click();
      a.remove();
    } catch (_) {}
    const imgEl = document.getElementById("shotPreviewImg");
    const dlEl = document.getElementById("shotDownloadLink");
    if (imgEl) imgEl.src = dataUrl;
    if (dlEl) { dlEl.href = dataUrl; dlEl.download = fname; }
    const sm = document.getElementById("shotModal");
    if (sm) sm.classList.add("show");
    showGlobalRefresh(`✅ 高清长图已生成并触发保存！若相册未弹出请长按预览图保存`, "done", 5500, false);
  } catch (e) {
    showGlobalRefresh("❌ 截图失败：" + esc((e && e.message) || e), "err", 5500, false);
  } finally {
    targetEl.classList.remove("capturing-shot");
    if (scrollEl) scrollEl.scrollTop = prevScroll;
    else if (opts.resetWindowScroll) window.scrollTo(0, prevScroll);
    if (btn) { btn.disabled = false; btn.textContent = origTxt; }
  }
}

async function captureHomeScreenshot() {
  const wrap = document.getElementById("mainHomeWrap");
  const tabNm = (TAB_TITLE_MAP[VIEW_TAB] || "看板").replace(/[^\u4e00-\u9fa5A-Za-z0-9]+/g, "");
  return captureDomScreenshot(wrap, {
    btnId: "btnHomeShot",
    bgColor: "#f1f5f9",
    expandTable: true,
    resetWindowScroll: true,
    loadingMsg: "📸 正在合成盯盘首页完整高清长图（含全部列与状态）...",
    fname: `V15.8盯盘首页_${tabNm}_${getBjPartsNow().dateStr}.png`,
  });
}

async function captureModalScreenshot(code) {
  const cStr = String(code || OPEN_CHART_CODE || "").trim();
  const s = (STATE.rows || []).find(x => String(x.code).trim() === cStr);
  const safeNm = String((s && s.name) || cStr).replace(/[\\/:*?"<>|\s]+/g, "");
  return captureDomScreenshot(document.getElementById("chartSheet"), {
    btnId: "btnModalShot",
    scrollEl: document.getElementById("chartModal"),
    bgColor: "#090d16",
    loadingMsg: "📸 正在合成高清完整诊断长图（含结论 + 分时 + 四联图）...",
    fname: `${safeNm}_${cStr}_V15.8诊断_${getBjPartsNow().dateStr}.png`,
  });
}

async function captureZoomScreenshot() {
  const s = (STATE.rows || []).find(x => String(x.code).trim() === String(OPEN_CHART_CODE || "").trim());
  const safeNm = String((s && s.name) || OPEN_CHART_CODE || "单图").replace(/[\\/:*?"<>|\s]+/g, "");
  return captureDomScreenshot(document.getElementById("chartZoomSheet"), {
    btnId: "btnZoomShot",
    bgColor: "#0b101b",
    loadingMsg: "📸 正在截取高清放大图...",
    fname: `${safeNm}_${ZOOM_OPEN_KEY || "chart"}_V15.8高清图_${getBjPartsNow().dateStr}.png`,
  });
}

async function captureProfileScreenshot(code) {
  const cStr = String(code || OPEN_CHART_CODE || "").trim();
  const s = (STATE.rows || []).find(x => String(x.code).trim() === cStr);
  const safeNm = String((s && s.name) || cStr).replace(/[\\/:*?"<>|\s]+/g, "");
  return captureDomScreenshot(document.getElementById("profileSheet"), {
    btnId: "btnProfShot",
    scrollEl: document.getElementById("profileSheet"),
    bgColor: "#0d1424",
    expandHeight: true,
    loadingMsg: "📸 正在截取完整板块/概念/公司简介长图...",
    fname: `${safeNm}_${cStr}_板块概念简介_${getBjPartsNow().dateStr}.png`,
  });
}

function buildUnifiedTopSummaryHtml(s) {
  const ctx = getLiveTimeContext();
  const pa = s._pa || evaluatePriceAction(s, ctx);
  const hf = s._hub || evaluateHubFactor(s, getActiveHub());
  const h = s._hold || evaluateHoldingAlert(s, pa);
  const code = String(s.code).trim();
  const inBatch = Array.isArray(MODAL_NAV_CODES) && MODAL_NAV_CODES.length > 1 && MODAL_NAV_CODES.includes(code);
  const pendingCnt = inBatch ? MODAL_NAV_CODES.filter(bc => {
    const br = (STATE.rows || []).find(x => String(x.code).trim() === bc);
    return br && isStockPendingCalc(br);
  }).length : (isStockPendingCalc(s) ? 1 : 0);
  const needCalc = pendingCnt > 0 || isRowStaleTech(s) || !CHARTS_MAP[code];
  const refBtnCls = needCalc ? "calc" : "primary";
  const refBtnTxt = needCalc ? "⚡ 本地秒算" : "🔄 刷新";

  const lwPart = parseTsParts(s.lw_ts);
  const lwBtnCls = s._lwExp ? "lw danger" : (s._lwWarn ? "lw warn" : "lw");
  const lwBtnTxt = s._lwExp ? "💰 老王复验" : (lwPart ? `💰 老王${lwPart.hmStr}` : "💰 验老王");
  const hasHold = Number(s.hold_cost || 0) > 0;
  const isManualNow = isRowManualOnly(s);

  return `
    <div class="cs-act-bar" data-html2canvas-ignore="true">
      <button class="cs-act-btn ${refBtnCls}" onclick="smartRefreshOrCalcModal('${esc(code)}', false)">${refBtnTxt}</button>
      <button class="cs-act-btn ${lwBtnCls}" onclick="goFetchLaowang(['${esc(code)}'],'${esc(code)}')">${lwBtnTxt}</button>
      <button class="cs-act-btn" onclick="openHoldModal('${esc(code)}')">💼 ${hasHold ? "改持仓" : "记持仓"}</button>
      <button class="cs-act-btn ${isManualNow ? 'done' : ''}" ${isManualNow ? 'disabled' : `onclick="promoteToManual('${esc(code)}')"`}>${isManualNow ? "✅ 已自选" : "⭐ 加自选"}</button>
      <button class="cs-act-btn shot" id="btnModalShot" onclick="captureModalScreenshot('${esc(code)}')">📸 截图保存</button>
    </div>
    ${buildPlainDiagnosisHtml(s, pa, hf, h)}
  `;
}

function bindSmartTap(el, onTap) {
  if (!el) return;
  let sx = 0, sy = 0, st = 0, active = false;
  el.addEventListener("pointerdown", (e) => {
    if (e.isPrimary === false) return;
    sx = e.clientX; sy = e.clientY; st = Date.now(); active = true;
  }, { passive: true });
  el.addEventListener("pointerup", (e) => {
    if (!active || e.isPrimary === false) return;
    active = false;
    const dist = Math.hypot(e.clientX - sx, e.clientY - sy);
    const dt = Date.now() - st;
    if (dist < 10 && dt < 480) onTap(e);
  });
  el.addEventListener("pointercancel", () => { active = false; });
}

function buildIntradayChartOption(s, fsData, pa, isZoomed) {
  const preC = Number(fsData.preClose || 0);
  const z = (pa && pa.z) ? pa.z : getLiveZones(s);
  const isHold = Number(s.hold_cost || 0) > 0;
  const holdCost = Number(s.hold_cost || 0);
  const stopPx = isHold && holdCost > 0 ? (holdCost * 0.955) : z.stop_line;
  const dipPx = z.dip_px;
  const split25Px = isHold && holdCost > 0 ? (holdCost * 1.030) : (z.split30_px || z.sell_lo);
  const sellHiPx = isHold && holdCost > 0 ? (holdCost * 1.060) : z.sell_hi;

  const validPriceOnly = [];
  const validPxs = [];
  fsData.prices.forEach((p, idx) => {
    if (p != null && !isNaN(Number(p)) && Number(p) > 0) {
      validPriceOnly.push(Number(p));
      validPxs.push(Number(p));
    }
    const av = fsData.avgs[idx];
    if (av != null && !isNaN(Number(av)) && Number(av) > 0) validPxs.push(Number(av));
  });
  const maxP = validPxs.length ? Math.max(...validPxs) : preC * 1.02;
  const minP = validPxs.length ? Math.min(...validPxs) : preC * 0.98;
  const maxDiff = Math.max(Math.abs(maxP - preC), Math.abs(minP - preC), preC * 0.012);
  const yMin = Math.round((preC - maxDiff * 1.15) * 100) / 100;
  const yMax = Math.round((preC + maxDiff * 1.15) * 100) / 100;

  // 彻底剔除导致 ECharts 5 手机端白屏的 piecewise visualMap + areaStyle.origin，改用 100% 稳定垂直渐变实现水上红/水下绿！
  const pMax = validPriceOnly.length ? Math.max(...validPriceOnly) : preC;
  const pMin = validPriceOnly.length ? Math.min(...validPriceOnly) : preC;
  let lineCol = "#ff453a";
  if (pMax <= preC) {
    lineCol = "#00e676";
  } else if (pMin >= preC) {
    lineCol = "#ff453a";
  } else if (typeof echarts !== "undefined" && echarts.graphic && echarts.graphic.LinearGradient) {
    const cut = Math.max(0.01, Math.min(0.99, (pMax - preC) / Math.max(pMax - pMin, 0.0001)));
    lineCol = new echarts.graphic.LinearGradient(0, 0, 0, 1, [
      { offset: 0, color: "#ff453a" },
      { offset: Math.max(0, cut - 0.002), color: "#ff453a" },
      { offset: Math.min(1, cut + 0.002), color: "#00e676" },
      { offset: 1, color: "#00e676" }
    ]);
  }

  const hitMarks = [];
  const hitLines = [{ yAxis: preC, lineStyle: { color: "#64748b", type: "dashed", width: 1.2 }, label: { show: isZoomed, formatter: `昨收 ${preC.toFixed(2)}`, color: "#94a3b8", fontSize: 10, position: "insideEndTop" } }];
  let hitStop = false, hitDip = false, hitSellHalf = false, hitSellHi = false;
  const hitSummaries = [];

  const isBoughtTodayHold = Boolean(isHold && s.hold_date && fsData.date && String(s.hold_date) >= String(fsData.date));
  const holdStartHm = isBoughtTodayHold ? String(s.hold_time || "15:01") : "09:30";
  const allowDipToday = isAllowedToBuyToday(s, pa);
  for (let i = 0; i < fsData.prices.length; i++) {
    const p = fsData.prices[i];
    if (p == null || !(p > 0)) continue;
    const tm = fsData.times[i];
    const holdActiveAtTm = isHold && (!isBoughtTodayHold || tm >= holdStartHm);
    if ((holdActiveAtTm || allowDipToday) && !hitStop && stopPx > 0 && p <= stopPx) {
      hitStop = true;
      hitMarks.push({ coord: [tm, p], value: "止损", itemStyle: { color: "#ef4444" }, label: { show: true, formatter: "止损", color: "#fff", fontSize: isZoomed ? 11 : 9.5, fontWeight: "bold", backgroundColor: "#dc2626", padding: [2, 4], borderRadius: 4, position: "bottom" } });
      hitLines.push({ yAxis: stopPx, lineStyle: { color: "rgba(239,68,68,0.65)", type: "dotted", width: 1 }, label: { show: isZoomed, formatter: `止损 ${stopPx.toFixed(2)}`, color: "#f87171", fontSize: 10, position: "insideStartBottom" } });
      hitSummaries.push(`🔴${tm}触止损`);
    }
    if (allowDipToday && !hitDip && dipPx > 0 && p <= dipPx * 1.004 && p > stopPx) {
      hitDip = true;
      hitMarks.push({ coord: [tm, p], value: "低吸", itemStyle: { color: "#22c55e" }, label: { show: true, formatter: "低吸", color: "#052e16", fontSize: isZoomed ? 11 : 9.5, fontWeight: "bold", backgroundColor: "#4ade80", padding: [2, 4], borderRadius: 4, position: "bottom" } });
      hitLines.push({ yAxis: dipPx, lineStyle: { color: "rgba(74,222,128,0.65)", type: "dotted", width: 1 }, label: { show: isZoomed, formatter: `绿吸 ${dipPx.toFixed(2)}`, color: "#4ade80", fontSize: 10, position: "insideStartTop" } });
      hitSummaries.push(`🟢${tm}入绿吸区`);
    }
    if (holdActiveAtTm && !hitSellHalf && split25Px > 0 && p >= split25Px) {
      hitSellHalf = true;
      hitMarks.push({ coord: [tm, p], value: "卖半", itemStyle: { color: "#f59e0b" }, label: { show: true, formatter: "卖半", color: "#0f172a", fontSize: isZoomed ? 11 : 9.5, fontWeight: "bold", backgroundColor: "#facc15", padding: [2, 4], borderRadius: 4, position: "top" } });
      hitLines.push({ yAxis: split25Px, lineStyle: { color: "rgba(250,204,21,0.55)", type: "dotted", width: 1 }, label: { show: isZoomed, formatter: `卖半 ${split25Px.toFixed(2)}`, color: "#facc15", fontSize: 10, position: "insideStartTop" } });
      hitSummaries.push(`🟡${tm}达卖半`);
    }
    if (holdActiveAtTm && !hitSellHi && sellHiPx > 0 && p >= sellHiPx) {
      hitSellHi = true;
      hitMarks.push({ coord: [tm, p], value: "锁利", itemStyle: { color: "#f97316" }, label: { show: true, formatter: "锁利", color: "#fff", fontSize: isZoomed ? 11 : 9.5, fontWeight: "bold", backgroundColor: "#ea580c", padding: [2, 4], borderRadius: 4, position: "top" } });
      hitLines.push({ yAxis: sellHiPx, lineStyle: { color: "rgba(249,115,22,0.65)", type: "dotted", width: 1 }, label: { show: isZoomed, formatter: `锁利 ${sellHiPx.toFixed(2)}`, color: "#fb923c", fontSize: 10, position: "insideStartTop" } });
      hitSummaries.push(`🟠${tm}达锁利`);
    }
  }

  const fs = isZoomed ? 11 : 9.5;
  const grid = isZoomed ? { left: 50, right: 48, top: 20, bottom: 26 } : { left: 42, right: 40, top: 12, bottom: 18 };
  const option = {
    backgroundColor: "#0b0e14",
    animation: false,
    grid,
    tooltip: isZoomed ? {
      trigger: "axis", confine: true, axisPointer: { type: "cross" },
      formatter: (params) => {
        if (!Array.isArray(params) || !params.length) return "";
        const tm = params[0].axisValue || "";
        const pObj = params.find(x => x.seriesName === "分时价");
        const aObj = params.find(x => x.seriesName === "均价");
        const px = pObj && pObj.value != null ? Number(pObj.value) : null;
        const av = aObj && aObj.value != null ? Number(aObj.value) : null;
        if (px == null) return `时间：${esc(tm)}（尚未开盘/无成交）`;
        const pct = preC > 0 ? ((px - preC) / preC * 100.0) : 0;
        const cTxt = pct >= 0 ? "#f87171" : "#4ade80";
        return `<div style="font-weight:700;margin-bottom:3px;">分时：${esc(tm)}</div>`
          + `<div>现价：<b style="color:${cTxt};">${px.toFixed(2)} (${pct >= 0 ? "+" : ""}${pct.toFixed(2)}%)</b></div>`
          + (av != null ? `<div>均价：<b>${av.toFixed(2)}</b>（${px >= av ? "站稳均价" : "压均线下"}）</div>` : "")
          + `<div>昨收基准：<b>${preC.toFixed(2)}</b></div>`;
      }
    } : { show: false },
    xAxis: {
      type: "category",
      data: fsData.times,
      boundaryGap: false,
      axisLabel: {
        color: "#94a3b8", fontSize: fs,
        interval: (idx, val) => (val === "09:30" || val === "10:30" || val === "11:30" || val === "14:00" || val === "15:00")
      },
      axisLine: { lineStyle: { color: "#1f2937" } }
    },
    yAxis: [
      {
        type: "value", min: yMin, max: yMax, splitNumber: 4,
        splitLine: { lineStyle: { color: "#161e2e" } },
        axisLabel: {
          color: (v) => (Number(v) > preC + 0.001 ? "#f87171" : (Number(v) < preC - 0.001 ? "#4ade80" : "#cbd5e1")),
          fontSize: fs,
          formatter: (v) => Number(v).toFixed(2)
        }
      },
      {
        type: "value", min: yMin, max: yMax, splitNumber: 4,
        splitLine: { show: false },
        axisLabel: {
          color: (v) => (Number(v) > preC + 0.001 ? "#f87171" : (Number(v) < preC - 0.001 ? "#4ade80" : "#cbd5e1")),
          fontSize: fs,
          formatter: (v) => preC > 0 ? `${((Number(v) - preC) / preC * 100).toFixed(1)}%` : ""
        }
      }
    ],
    series: [
      {
        name: "分时价",
        type: "line",
        z: 5,
        data: fsData.prices,
        showSymbol: false,
        connectNulls: false,
        lineStyle: { width: isZoomed ? 2.2 : 1.9, color: lineCol },
        markLine: { silent: true, symbol: "none", data: hitLines },
        markPoint: hitMarks.length ? { symbol: "circle", symbolSize: isZoomed ? 7 : 5, data: hitMarks } : undefined
      },
      {
        name: "均价",
        type: "line",
        z: 4,
        data: fsData.avgs,
        showSymbol: false,
        connectNulls: false,
        lineStyle: { width: isZoomed ? 1.5 : 1.3, color: "#facc15" }
      }
    ]
  };
  return { option, hitSummaries };
}

function renderIntradaySection(s, fsData) {
  if (INTRADAY_CHART_INST) { try { INTRADAY_CHART_INST.dispose(); } catch (_) {} INTRADAY_CHART_INST = null; }
  const wrap = document.getElementById("csIntradayWrap");
  if (!wrap) return;
  if (!fsData) {
    wrap.innerHTML = `<div class="intraday-box" style="padding:14px;text-align:center;color:#94a3b8;font-size:12px;">暂无当日分时数据（点上方「🔄 刷新」重试）</div>`;
    return;
  }
  const pa = s._pa || evaluatePriceAction(s, getLiveTimeContext());
  const wj = analyzeIntradayWashout(s, fsData);
  s._wash = wj;
  // 刷新顶部人话诊断卡里的分时净流数字与持仓防卖飞状态
  if (Number(s.hold_cost || 0) > 0) s._hold = evaluateHoldingAlert(s, pa);
  const topEl = document.getElementById("csTopDiagContainer");
  if (topEl && OPEN_CHART_CODE === String(s.code).trim()) {
    topEl.innerHTML = buildUnifiedTopSummaryHtml(s);
  }
  // 彻底精简：只在「真持仓 / 真出货 / 昨板防卖飞 / 右侧低吸或防飞刀」时显示1行极简醒目提醒，平常震荡不堆盒子！
  let miniAlertHtml = "";
  const isHold = Number(s.hold_cost || 0) > 0;
  if (wj) {
    if (wj.dipConfirmHtml) {
      miniAlertHtml = wj.dipConfirmHtml;
    } else if (wj.isTrueDump) {
      miniAlertHtml = `<div class="fs-mini-alert dump">🚨 分时警报：${esc(wj.title)} — 别当洗盘，优先撤！</div>`;
    } else if (isHold && wj.shieldOn) {
      miniAlertHtml = `<div class="fs-mini-alert ${wj.cls || 'shield'}">${esc(wj.badge)}：${esc(wj.title)}</div>`;
    }
  }
  const built = buildIntradayChartOption(s, fsData, pa, false);
  const lastPct = fsData.preClose > 0 ? ((fsData.lastPx - fsData.preClose) / fsData.preClose * 100.0) : 0;
  const aboveBase = fsData.lastPx >= fsData.preClose;
  const statusPills = [
    `<span class="fs-tag ${aboveBase ? 'up' : 'dn'}">${aboveBase ? "水上红" : "水下绿"} ${lastPct >= 0 ? "+" : ""}${lastPct.toFixed(2)}%</span>`,
    `<span>昨收 ${fsData.preClose.toFixed(2)} ｜ 均价 ${fsData.lastAvg ? fsData.lastAvg.toFixed(2) : "-"}</span>`,
    ...(wj ? [`<span>净流 ${wj.netFlowPct >= 0 ? "+" : ""}${wj.netFlowPct.toFixed(0)}%</span>`] : []),
    ...(built.hitSummaries.length ? built.hitSummaries.map(x => `<span class="fs-tag hit">${esc(x)}</span>`) : [])
  ];
  wrap.innerHTML = `
    <div class="intraday-box" id="paneBoxFS">
      ${miniAlertHtml}
      <div class="pane-hd-row">
        <div class="pane-txt" style="color:#f8fafc;"><b>📈 当日实时分时</b>（${esc(fsData.date || "")} ${esc(fsData.lastTime || "")} · 水上红 / 水下绿 / 黄线均价）</div>
        <span class="pane-zoom-tag" data-html2canvas-ignore="true">🔍放大</span>
      </div>
      <div id="chIntraday" class="c-intraday"></div>
      <div class="fs-status-pills">${statusPills.join("")}</div>
    </div>
  `;
  if (typeof echarts !== "undefined") {
    INTRADAY_CHART_INST = echarts.init(document.getElementById("chIntraday"));
    INTRADAY_CHART_INST.setOption(built.option);
  }
  bindSmartTap(document.getElementById("paneBoxFS"), () => openChartZoom("fs"));
}

function sliceChartData(d, keepN) {
  if (!d || !Array.isArray(d.dates) || d.dates.length <= keepN) return d;
  const off = d.dates.length - keepN;
  const sl = (arr) => Array.isArray(arr) ? arr.slice(off) : arr;
  const shiftMarks = (marks) => Array.isArray(marks)
    ? marks.filter(m => Array.isArray(m) && Number(m[0]) >= off).map(m => [Number(m[0]) - off, m[1], m[2], m[3], m[4]])
    : [];
  return {
    dates: sl(d.dates),
    ohlc: sl(d.ohlc),
    ma5: sl(d.ma5),
    life: sl(d.life),
    brk_line: sl(d.brk_line),
    ma60: sl(d.ma60),
    up_rail: sl(d.up_rail),
    dn_rail: sl(d.dn_rail),
    c1_marks: shiftMarks(d.c1_marks),
    c2_bars: sl(d.c2_bars),
    c2_ma: sl(d.c2_ma),
    c2_marks: shiftMarks(d.c2_marks),
    l_rows: Array.isArray(d.l_rows) ? d.l_rows.map(row => sl(row)) : d.l_rows,
    c4_pos: sl(d.c4_pos),
    c4_neg: sl(d.c4_neg),
    c4_er: sl(d.c4_er),
    squeeze: sl(d.squeeze),
  };
}

function buildSingleChartOption(chartKey, s, dRaw, isZoomed) {
  // 小图预览仅画最近42个交易日让K线粗壮清晰；点开放大后看全部75天完整历史！
  const d = isZoomed ? dRaw : sliceChartData(dRaw, 42);
  const fs = isZoomed ? 11 : 9.5;
  const mfs = isZoomed ? 12 : 10;
  const grid = isZoomed ? { left: 48, right: 14, top: 18, bottom: 26 } : { left: 38, right: 8, top: 12, bottom: 18 };
  const fmtPx = (v) => (v === null || v === undefined || v === "-" || isNaN(Number(v))) ? "-" : Number(v).toFixed(2);
  if (chartKey === "c1") {
    const c1Series = [
      {
        name: "当日行情", type: "candlestick", z: 6, data: d.ohlc,
        barWidth: isZoomed ? "62%" : "68%", barMinWidth: isZoomed ? 4 : 3.5, barMaxWidth: isZoomed ? 14 : 9,
        itemStyle: { color: "#ff3b30", color0: "#00e676", borderColor: "#ff3b30", borderColor0: "#00e676", borderWidth: 1.1 },
        markPoint: { symbol: "circle", symbolSize: 1, z: 8, data: (d.c1_marks || []).map(m => ({ coord: [m[0], m[1]], value: m[2], label: { show: true, formatter: m[2], color: m[3], fontSize: mfs, fontWeight: "bold", position: m[4] === "low" ? "bottom" : "top" } })) }
      },
      { name: "5日线", type: "line", z: 2, data: d.ma5, showSymbol: false, lineStyle: { width: isZoomed ? 1.2 : 0.9, color: "rgba(255,255,255,0.72)" } },
      { name: "生命线", type: "line", z: 3, data: d.life, showSymbol: false, lineStyle: { width: isZoomed ? 2.0 : 1.5, color: "#ffd60a" } },
      { name: "破防线", type: "line", z: 3, data: d.brk_line, showSymbol: false, lineStyle: { width: 1.2, type: "dashed", color: "#00d966" } },
      { name: "60日线", type: "line", z: 2, data: d.ma60, showSymbol: false, lineStyle: { width: 1.1, type: "dotted", color: "#94a3b8" } },
    ];
    // 上下轨仅在放大后显示，避免小图里6条线把K线埋掉
    if (isZoomed) {
      c1Series.push(
        { name: "上轨", type: "line", z: 1, data: d.up_rail, showSymbol: false, lineStyle: { width: 1, type: "dotted", color: "rgba(255,153,51,0.75)" } },
        { name: "下轨", type: "line", z: 1, data: d.dn_rail, showSymbol: false, lineStyle: { width: 1, type: "dotted", color: "rgba(0,119,170,0.75)" } }
      );
    }
    return {
      backgroundColor: "#0b0e14", animation: false, grid,
      tooltip: isZoomed ? {
        trigger: "axis", confine: true, axisPointer: { type: "cross" },
        formatter: (params) => {
          if (!Array.isArray(params) || !params.length) return "";
          const dt = params[0].axisValue || "";
          const rows = [`<div style="font-weight:700;margin-bottom:4px;">日期：${esc(dt)}</div>`];
          params.forEach(p => {
            if (p.seriesType === "candlestick") {
              const raw = Array.isArray(p.data) ? p.data : (Array.isArray(p.value) ? p.value : null);
              if (raw && raw.length >= 4) {
                const ohlc = raw.length >= 5 ? raw.slice(1, 5) : raw;
                rows.push(`<div style="margin-bottom:2px;">${p.marker}<b>当日行情</b></div>`);
                rows.push(`<div style="padding-left:10px;">开盘：<b>${fmtPx(ohlc[0])}</b> ｜ 收盘：<b>${fmtPx(ohlc[1])}</b></div>`);
                rows.push(`<div style="padding-left:10px;">最低：<b>${fmtPx(ohlc[2])}</b> ｜ 最高：<b>${fmtPx(ohlc[3])}</b></div>`);
              }
            } else {
              const val = Array.isArray(p.value) ? p.value[1] : p.value;
              rows.push(`<div>${p.marker}${esc(p.seriesName)}：<b>${fmtPx(val)}</b></div>`);
            }
          });
          return rows.join("");
        }
      } : { show: false },
      xAxis: { type: "category", data: d.dates, axisLabel: { color: "#94a3b8", fontSize: fs } },
      yAxis: { scale: true, splitLine: { lineStyle: { color: "#1b2230" } }, axisLabel: { color: "#94a3b8", fontSize: fs } },
      series: c1Series
    };
  }
  if (chartKey === "c4") {
    const c4Series = [
      { name: "积极信号", type: "bar", stack: "r", data: d.c4_pos, label: { show: true, position: "top", formatter: p => p.data.lbl || "", color: "#ffd60a", fontSize: mfs, fontWeight: "bold" } },
      { name: "风控排雷", type: "bar", stack: "r", data: d.c4_neg, label: { show: true, position: "bottom", formatter: p => p.data.lbl || "", color: "#00d966", fontSize: mfs, fontWeight: "bold" } },
      { name: "缩量压紧", type: "scatter", symbolSize: isZoomed ? 6 : 4.5, data: (d.squeeze || []).map((v, idx) => v ? [idx, 0] : null).filter(Boolean), itemStyle: { color: "#ffd60a" } }
    ];
    if (Array.isArray(d.c4_er) && d.c4_er.length) c4Series.push({ name: "趋势效率", type: "line", data: d.c4_er, showSymbol: false, smooth: true, lineStyle: { width: isZoomed ? 2 : 1.5, color: "#a855f7", opacity: 0.92 }, markLine: { silent: true, symbol: "none", lineStyle: { color: "#334155", type: "dashed" }, data: [{ yAxis: 0 }] } });
    return {
      backgroundColor: "#0b0e14", animation: false, grid,
      tooltip: isZoomed ? {
        trigger: "axis", confine: true,
        formatter: (params) => {
          if (!Array.isArray(params) || !params.length) return "";
          const dt = params[0].axisValue || "";
          const rows = [`<div style="font-weight:700;margin-bottom:4px;">日期：${esc(dt)}</div>`];
          params.forEach(p => {
            if (p.seriesName === "缩量压紧") { rows.push(`<div>${p.marker}缩量压紧：<b>触发</b></div>`); return; }
            const lbl = (p.data && p.data.lbl) ? `【${esc(p.data.lbl)}】` : "";
            const val = (p.data && typeof p.data === "object" && p.data.value !== undefined) ? p.data.value : p.value;
            if ((p.seriesName === "积极信号" || p.seriesName === "风控排雷") && Number(val || 0) === 0) return;
            rows.push(`<div>${p.marker}${esc(p.seriesName)}：<b>${lbl}${val ?? "-"}</b></div>`);
          });
          return rows.join("");
        }
      } : { show: false },
      xAxis: { type: "category", data: d.dates, axisLabel: { color: "#94a3b8", fontSize: fs } },
      yAxis: { min: -7, max: 7, splitLine: { lineStyle: { color: "#1b2230" } }, axisLabel: { show: false } },
      series: c4Series
    };
  }
  if (chartKey === "c2") {
    return {
      backgroundColor: "#0b0e14", animation: false, grid,
      tooltip: isZoomed ? { trigger: "axis", confine: true } : { show: false },
      xAxis: { type: "category", data: d.dates, axisLabel: { color: "#94a3b8", fontSize: fs } },
      yAxis: { splitLine: { lineStyle: { color: "#1b2230" } }, axisLabel: { color: "#94a3b8", fontSize: fs } },
      series: [
        { name: "资金流", type: "bar", data: d.c2_bars, markPoint: { symbol: "circle", symbolSize: 1, data: (d.c2_marks || []).map(m => ({ coord: [m[0], m[1]], label: { show: true, formatter: m[2], color: m[3], fontSize: mfs, fontWeight: "bold" } })) } },
        { name: "资金均", type: "line", data: d.c2_ma, showSymbol: false, lineStyle: { width: isZoomed ? 1.5 : 1, type: "dashed", color: "#9ca3af" } }
      ]
    };
  }
  const lNames = ["6拐点","5动能","4承接","3量能","2多空","1大势"], lCells = [];
  for (let r = 0; r < 6; r++) for (let x = 0; x < d.dates.length; x++) lCells.push({ value: [x, r, 1], itemStyle: { color: d.l_rows[5 - r][x], borderColor: "#0b0e14", borderWidth: 1 } });
  return {
    backgroundColor: "#0b0e14", animation: false,
    grid: isZoomed ? { left: 54, right: 14, top: 10, bottom: 26 } : { left: 42, right: 8, top: 4, bottom: 18 },
    tooltip: isZoomed ? { trigger: "item", confine: true, formatter: (p) => `${esc(d.dates[p.value[0]] || "")} · ${esc(lNames[p.value[1]] || "")}` } : { show: false },
    xAxis: { type: "category", data: d.dates, axisLabel: { color: "#94a3b8", fontSize: fs } },
    yAxis: { type: "category", data: lNames, axisLabel: { color: "#cbd5e1", fontSize: fs } },
    series: [{ type: "heatmap", data: lCells }]
  };
}

// ==================== V16.0 0.2秒手机本地增量四联图计算引擎（历史K线复用 + 当日实时拼接） ====================
const KLINE_HIST_CACHE = {};
const KLINE_STORE_KEY = "DWL_KLINE_HIST_V1";
let SH_BULL_MAP_LOCAL = null;
let SH_BULL_PROMISE = null;

function _loadKlineSessionStore() {
  try {
    const raw = JSON.parse(sessionStorage.getItem(KLINE_STORE_KEY) || "null");
    const today = getEffectiveTradeDate() || getBjPartsNow().dateStr;
    if (raw && raw.d === today && raw.m && typeof raw.m === "object") return raw.m;
  } catch (_) {}
  return {};
}
function _saveKlineSessionEntry(code, bars) {
  try {
    const today = getEffectiveTradeDate() || getBjPartsNow().dateStr;
    const m = _loadKlineSessionStore();
    m[code] = bars.slice(-160);
    const keys = Object.keys(m);
    if (keys.length > 45) {
      keys.slice(0, keys.length - 45).forEach(k => delete m[k]);
    }
    sessionStorage.setItem(KLINE_STORE_KEY, JSON.stringify({ d: today, m }));
  } catch (_) {}
}

function fetchQqDailyKlineJs(sym, days=180) {
  return new Promise(resolve => {
    const vName = `_dwlKl_${sym}_${Math.floor(Math.random() * 1000000)}`;
    const sc = document.createElement("script");
    let done = false;
    const finish = (val) => {
      if (done) return; done = true; clearTimeout(timer);
      try { delete window[vName]; } catch (_) { window[vName] = undefined; }
      try { sc.remove(); } catch (_) {}
      resolve(val);
    };
    const timer = setTimeout(() => finish(null), 4800);
    sc.onload = () => {
      try {
        const node = window[vName] && window[vName].data && window[vName].data[sym];
        const arr = (node && (node.qfqday || node.day)) || null;
        if (Array.isArray(arr) && arr.length >= 20) {
          const bars = [];
          for (let i = 0; i < arr.length; i++) {
            const it = arr[i];
            if (!Array.isArray(it) || it.length < 6) continue;
            const d = String(it[0] || "").slice(0, 10);
            const o = parseFloat(it[1]), c = parseFloat(it[2]), h = parseFloat(it[3]), l = parseFloat(it[4]), v = parseFloat(it[5]);
            if (d && o > 0 && c > 0 && h > 0 && l > 0) bars.push({ d, o, c, h, l, v: isNaN(v) ? 0 : v });
          }
          if (bars.length >= 20) return finish(bars);
        }
      } catch (_) {}
      finish(null);
    };
    sc.onerror = () => finish(null);
    sc.src = `https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?_var=${vName}&param=${sym},day,,,${days},qfq&_=${Date.now()}`;
    document.head.appendChild(sc);
  });
}

async function fetchEmDailyKlineJs(code, days=180) {
  const cStr = String(code || "").trim();
  const secid = `${(cStr.startsWith("6") || cStr.startsWith("9")) ? "1" : "0"}.${cStr}`;
  const res = await jsonpRequest(`https://push2his.eastmoney.com/api/qt/stock/kline/get?secid=${secid}&klt=101&fqt=1&lmt=${days}&end=20500101&fields1=f1,f2,f3,f4,f5,f6&fields2=f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61`, "cb", 4800);
  const klines = res && res.data && Array.isArray(res.data.klines) ? res.data.klines : null;
  if (!klines || klines.length < 20) return null;
  const bars = [];
  for (let i = 0; i < klines.length; i++) {
    const p = String(klines[i] || "").split(",");
    if (p.length < 6) continue;
    const d = p[0].slice(0, 10);
    const o = parseFloat(p[1]), c = parseFloat(p[2]), h = parseFloat(p[3]), l = parseFloat(p[4]), v = parseFloat(p[5]);
    if (d && o > 0 && c > 0 && h > 0 && l > 0) bars.push({ d, o, c, h, l, v: isNaN(v) ? 0 : v });
  }
  return bars.length >= 20 ? bars : null;
}

async function fetchShBullMapLocal() {
  if (SH_BULL_MAP_LOCAL) return SH_BULL_MAP_LOCAL;
  if (SH_BULL_PROMISE) return SH_BULL_PROMISE;
  SH_BULL_PROMISE = (async () => {
    const bars = await fetchQqDailyKlineJs("sh000001", 160);
    const mp = {};
    if (bars && bars.length >= 20) {
      for (let i = 0; i < bars.length; i++) {
        if (i < 19) { mp[bars[i].d] = true; continue; }
        let sum = 0;
        for (let j = i - 19; j <= i; j++) sum += bars[j].c;
        mp[bars[i].d] = (bars[i].c >= sum / 20.0);
      }
      SH_BULL_MAP_LOCAL = mp;
    }
    return mp;
  })();
  try { return await SH_BULL_PROMISE; } finally { SH_BULL_PROMISE = null; }
}

async function fetchDailyKlineLocal(code, forceHist=false) {
  const cStr = String(code || "").trim();
  if (!cStr) return null;
  const today = getEffectiveTradeDate() || getBjPartsNow().dateStr;
  if (!forceHist && KLINE_HIST_CACHE[cStr] && KLINE_HIST_CACHE[cStr].d === today) {
    return KLINE_HIST_CACHE[cStr].bars;
  }
  if (!forceHist) {
    const stored = _loadKlineSessionStore();
    if (stored[cStr] && Array.isArray(stored[cStr]) && stored[cStr].length >= 20) {
      KLINE_HIST_CACHE[cStr] = { d: today, bars: stored[cStr] };
      return stored[cStr];
    }
  }
  const sym = getPrefix(cStr) + cStr;
  let bars = await fetchQqDailyKlineJs(sym, 180);
  if (!bars) bars = await fetchEmDailyKlineJs(cStr, 180);
  if (bars && bars.length >= 20) {
    KLINE_HIST_CACHE[cStr] = { d: today, bars };
    _saveKlineSessionEntry(cStr, bars);
  }
  return bars;
}

function spliceLiveBarOntoHist(histBars, r) {
  const out = histBars.map(b => ({ d: b.d, o: b.o, c: b.c, h: b.h, l: b.l, v: b.v }));
  if (!r || !(Number(r.price || 0) > 0)) return out;
  const liveD = LIVE_QUOTE_DATE || getEffectiveTradeDate() || getBjPartsNow().dateStr;
  const px = Number(r.price), op = Number(r.day_open || px), hi = Math.max(Number(r.day_high || px), px, op), lo = Math.min(Number(r.day_low || px) || px, px, op);
  const rawAmt = Number(r.raw_amt_wan || r.amt_wan || 0);
  const estVolHand = (rawAmt > 0 && px > 0) ? Math.round((rawAmt * 10000.0) / (px * 100.0)) : 0;
  const last = out[out.length - 1];
  if (last && last.d === liveD) {
    last.o = op > 0 ? op : last.o;
    last.c = px;
    last.h = Math.max(last.h, hi);
    last.l = Math.min(last.l, lo);
    if (estVolHand > 0) last.v = Math.max(last.v, estVolHand);
  } else if (last && liveD > last.d) {
    out.push({ d: liveD, o: op, c: px, h: hi, l: lo, v: estVolHand || last.v });
  }
  return out;
}

function computeLocalFourCharts(code, histBars, r, shBullMap) {
  const bars = spliceLiveBarOntoHist(histBars, r);
  const n = bars.length;
  if (n < 25) return null;
  const O = bars.map(b => b.o), H = bars.map(b => b.h), L = bars.map(b => b.l), C = bars.map(b => b.c), V = bars.map(b => b.v);
  const D = bars.map(b => b.d);
  const ctx = getLiveTimeContext();
  const isLiveToday = Boolean(ctx.isLive && D[n - 1] === (LIVE_QUOTE_DATE || ctx.bjDate));
  const vrScale = (isLiveToday && ctx.volRatio > 0.05) ? ctx.volRatio : 1.0;

  const sma = (arr, win) => {
    const out = new Array(arr.length).fill(null);
    let s = 0;
    for (let i = 0; i < arr.length; i++) {
      s += arr[i];
      if (i >= win) s -= arr[i - win];
      if (i >= win - 1) out[i] = s / win;
    }
    return out;
  };
  const ema = (arr, span) => {
    const out = new Array(arr.length).fill(0);
    const k = 2.0 / (span + 1);
    out[0] = arr[0];
    for (let i = 1; i < arr.length; i++) out[i] = arr[i] * k + out[i - 1] * (1 - k);
    return out;
  };

  const ma3 = sma(C, 3), ma5 = sma(C, 5), ma6 = sma(C, 6), ma10 = sma(C, 10), ma12 = sma(C, 12), ma20 = sma(C, 20), ma24 = sma(C, 24), ma60 = sma(C, 60);
  const vma5 = sma(V, 5);
  const bbi = new Array(n).fill(null);
  const upRail = new Array(n).fill(null), dnRail = new Array(n).fill(null);
  for (let i = 0; i < n; i++) {
    if (ma3[i] != null && ma6[i] != null && ma12[i] != null && ma24[i] != null) {
      bbi[i] = (ma3[i] + ma6[i] + ma12[i] + ma24[i]) / 4.0;
    } else if (ma20[i] != null) {
      bbi[i] = ma20[i];
    }
    if (i >= 19 && ma20[i] != null) {
      let sq = 0;
      for (let j = i - 19; j <= i; j++) { const df = C[j] - ma20[i]; sq += df * df; }
      const std20 = Math.sqrt(sq / 20.0);
      upRail[i] = ma20[i] + 2.0 * std20;
      dnRail[i] = ma20[i] - 2.0 * std20;
    }
  }
  const ema12 = ema(C, 12), ema26 = ema(C, 26);
  const dif = ema12.map((v, i) => v - ema26[i]);
  const dea = ema(dif, 9);

  // 估算主力资金流（价量实体强度 × 量比加权）
  const zjFlow = new Array(n).fill(0);
  for (let i = 1; i < n; i++) {
    const vEff = (i === n - 1) ? (V[i] / vrScale) : V[i];
    const vr = (vma5[i - 1] && vma5[i - 1] > 0) ? Math.min(vEff / vma5[i - 1], 4.5) : 1.0;
    const rng = Math.max(H[i] - L[i], C[i - 1] * 0.005);
    const bodyBias = (C[i] - O[i]) / rng;
    const pct = (C[i] - C[i - 1]) / Math.max(C[i - 1], 0.01) * 100.0;
    const rawF = (pct * 1.45 + bodyBias * 4.2) * Math.sqrt(Math.max(vr, 0.3));
    zjFlow[i] = Math.round(Math.max(-28, Math.min(28, rawF)) * 10) / 10;
  }
  const zjMa = ema(zjFlow, 5);

  // 10日 Kaufman 效率比 + 20日箱体振幅 + 筹码近似（基于成交量加权分布）
  const er10 = new Array(n).fill(0);
  const sqz = new Array(n).fill(0);
  for (let i = 10; i < n; i++) {
    let path = 0;
    for (let j = i - 9; j <= i; j++) path += Math.abs(C[j] - C[j - 1]);
    const dir = C[i] - C[i - 10];
    er10[i] = path > 1e-6 ? Math.round((dir / path) * 5.0 * 100) / 100 : 0;
    if (i >= 20) {
      let hi20 = -1, lo20 = 1e9;
      for (let j = i - 19; j <= i; j++) { if (H[j] > hi20) hi20 = H[j]; if (L[j] < lo20) lo20 = L[j]; }
      const amp20 = lo20 > 0 ? ((hi20 - lo20) / lo20 * 100.0) : 99;
      const vEff = (i === n - 1) ? (V[i] / vrScale) : V[i];
      if (amp20 <= 15.0 && vma5[i] > 0 && vEff <= vma5[i] * 0.92) sqz[i] = 1;
    }
  }

  // 筹码近似（最近60日衰减量能加权成本分布）
  const lastC = C[n - 1];
  const chipPts = [];
  let totalW = 0, winW = 0, botW = 0;
  const chipStart = Math.max(0, n - 75);
  for (let i = chipStart; i < n; i++) {
    const age = (n - 1) - i;
    const w = Math.max(V[i], 1) * Math.pow(0.955, age);
    const typ = (H[i] + L[i] + 2 * C[i]) / 4.0;
    chipPts.push([typ, w]);
    totalW += w;
    if (typ <= lastC * 1.002) winW += w;
    if (typ >= lastC * 0.88 && typ <= lastC * 1.005) botW += w;
  }
  chipPts.sort((a, b) => a[0] - b[0]);
  let accW = 0, p10 = lastC * 0.9, p90 = lastC * 1.1;
  for (let i = 0; i < chipPts.length; i++) {
    accW += chipPts[i][1];
    if (accW >= totalW * 0.10 && p10 === lastC * 0.9) p10 = chipPts[i][0];
    if (accW >= totalW * 0.90) { p90 = chipPts[i][0]; break; }
  }
  const scrEst = (p90 + p10) > 0 ? Math.round(((p90 - p10) / (p90 + p10) * 100.0) * 10) / 10 : 16.0;
  const winnerEst = totalW > 0 ? Math.round((winW / totalW) * 100.0) : 50;
  const botSupEst = totalW > 0 ? Math.round((botW / totalW) * 100.0) : 20;

  // 逐日 6 灯 & 信号标注（仅输出最后75天以1:1对齐图表）
  const keepN = Math.min(75, n);
  const off = n - keepN;
  const datesOut = [], ohlcOut = [], ma5Out = [], lifeOut = [], brkOut = [], ma60Out = [], upOut = [], dnOut = [];
  const c1Marks = [], c2Bars = [], c2MaOut = [], c2Marks = [];
  const lRows = [[], [], [], [], [], []];
  const c4Pos = [], c4Neg = [], c4Er = [], sqzOut = [];
  const r2 = (v) => (v == null || isNaN(v)) ? null : Math.round(v * 100) / 100;

  let lastLights = 0, lastPosTag = "", lastNegTag = "", lastNegReason = "";
  const shBullNow = getLiveShBull20().bull20;
  for (let idx = 0; idx < keepN; idx++) {
    const i = off + idx;
    const prevC = i > 0 ? C[i - 1] : O[i];
    const pct = prevC > 0 ? ((C[i] - prevC) / prevC * 100.0) : 0;
    const rng = Math.max(H[i] - L[i], 0.001);
    const upShd = (H[i] - Math.max(O[i], C[i])) / rng;
    const loShd = (Math.min(O[i], C[i]) - L[i]) / rng;
    const vEff = (i === n - 1) ? (V[i] / vrScale) : V[i];
    const vr = (i > 0 && vma5[i - 1] > 0) ? (vEff / vma5[i - 1]) : 1.0;
    const aboveBbi = bbi[i] != null ? (C[i] >= bbi[i] * 0.998) : true;
    const aboveMa5 = ma5[i] != null ? (C[i] >= ma5[i] * 0.998) : true;

    const l1 = (shBullMap && (D[i] in shBullMap)) ? shBullMap[D[i]] : shBullNow;
    const l2 = aboveBbi;
    const l3 = (C[i] >= O[i] && vr >= 1.08) || (aboveBbi && vr <= 0.88 && pct >= -2.0);
    const l4 = aboveMa5 || (loShd >= 0.35 && pct >= -2.5);
    const l5 = (dif[i] >= dea[i]) || (ma5[i] != null && ma10[i] != null && ma5[i] >= ma10[i] && C[i] >= ma10[i]);
    let hi5 = 0;
    for (let j = Math.max(0, i - 5); j < i; j++) if (H[j] > hi5) hi5 = H[j];
    const l6 = (pct > 0.5 && (C[i] >= hi5 * 0.995 || (i >= 2 && C[i - 1] <= C[i - 2] && C[i] > O[i])));
    const lightsArr = [l1, l2, l3, l4, l5, l6];
    const lCnt = lightsArr.filter(Boolean).length;
    for (let rIdx = 0; rIdx < 6; rIdx++) lRows[rIdx].push(lightsArr[rIdx] ? "#ff3b30" : "#1f2937");

    let hi15 = 0, lo15 = 1e9;
    for (let j = Math.max(0, i - 15); j < i; j++) { if (H[j] > hi15) hi15 = H[j]; if (L[j] < lo15) lo15 = L[j]; }
    const isDi = (L[i] <= lo15 * 1.015 && loShd >= 0.30 && pct >= -1.8 && vr <= 1.25);
    const isTu = (hi15 > 0 && C[i] > hi15 && pct >= 3.0 && vr >= 1.55 && upShd < 0.32);
    const isQi = (!isTu && aboveBbi && pct >= 2.6 && C[i] > O[i] && vr >= 1.25 && upShd < 0.30 && (i > 0 && bbi[i - 1] != null && (C[i - 1] <= bbi[i - 1] * 1.02 || lCnt <= 4)));
    const isXi = (!isTu && !isQi && aboveBbi && ma5[i] != null && L[i] <= ma5[i] * 1.008 && C[i] >= ma5[i] * 0.992 && vr <= 0.90 && pct >= -2.2 && pct <= 2.2);
    const isLei = (upShd >= 0.48 && vr >= 1.8 && pct < 3.0);
    const isPo = (bbi[i] != null && i > 0 && bbi[i - 1] != null && C[i - 1] >= bbi[i - 1] && C[i] < bbi[i] * 0.988 && pct <= -2.5);
    const isLuo = (!isPo && pct <= -4.0 && vr >= 1.45 && C[i] < O[i]);

    let pVal = 0, pLbl = "", pCol = "#ffd60a";
    if (isTu) { pVal = 5; pLbl = "突"; pCol = "#38bdf8"; }
    else if (isQi) { pVal = 4.5; pLbl = "启"; pCol = "#facc15"; }
    else if (isXi) { pVal = 3.5; pLbl = "吸"; pCol = "#4ade80"; }
    else if (isDi) { pVal = 3.0; pLbl = "底"; pCol = "#a855f7"; }

    let nVal = 0, nLbl = "", nReason = "";
    if (isLei) { nVal = -5; nLbl = "雷"; nReason = `【雷】放量(${vr.toFixed(1)}x)长上影滞涨回落(上影${Math.round(upShd*100)}%)`; }
    else if (isPo) { nVal = -4.5; nLbl = "破"; nReason = `【破】放量收阴(${pct.toFixed(1)}%)有效跌破生命线`; }
    else if (isLuo) { nVal = -4.0; nLbl = "落"; nReason = `【落】放量阴跌(${pct.toFixed(1)}%)派发预警`; }

    datesOut.push(D[i].slice(5, 10));
    ohlcOut.push([r2(O[i]), r2(C[i]), r2(L[i]), r2(H[i])]);
    ma5Out.push(r2(ma5[i]));
    lifeOut.push(aboveBbi ? r2(bbi[i]) : null);
    brkOut.push(!aboveBbi ? r2(bbi[i]) : null);
    ma60Out.push(r2(ma60[i]));
    upOut.push(r2(upRail[i]));
    dnOut.push(r2(dnRail[i]));
    if (pLbl) c1Marks.push([idx, r2(L[i] * 0.985), pLbl, pCol, "low"]);
    if (nLbl) c1Marks.push([idx, r2(H[i] * 1.015), nLbl, "#00e676", "high"]);

    const zf = zjFlow[i];
    c2Bars.push({ value: zf, itemStyle: { color: zf >= 0 ? "#ff453a" : "#38bdf8" } });
    c2MaOut.push(r2(zjMa[i]));
    if (pLbl && zf > 2.5) c2Marks.push([idx, zf, pLbl, pCol]);
    else if (nLbl && zf < -2.5) c2Marks.push([idx, zf, nLbl, "#4ade80"]);

    c4Pos.push({ value: pVal, lbl: pLbl, itemStyle: { color: pCol } });
    c4Neg.push({ value: nVal, lbl: nLbl, itemStyle: { color: "#00d966" } });
    c4Er.push(er10[i]);
    sqzOut.push(sqz[i]);
    if (i === n - 1) { lastLights = lCnt; lastPosTag = pLbl; lastNegTag = nLbl; lastNegReason = nReason; }
  }

  let hi20 = -1, lo20 = 1e9;
  for (let j = Math.max(0, n - 20); j < n; j++) { if (H[j] > hi20) hi20 = H[j]; if (L[j] < lo20) lo20 = L[j]; }
  const boxAmp20 = lo20 > 0 ? Math.round(((hi20 - lo20) / lo20 * 100.0) * 10) / 10 : null;
  const idx60 = Math.max(0, n - 61);
  const gain60 = C[idx60] > 0 ? Math.round(((lastC - C[idx60]) / C[idx60] * 100.0) * 10) / 10 : null;
  let hiAll = -1, loAll = 1e9;
  for (let j = 0; j < n; j++) { if (H[j] > hiAll) hiAll = H[j]; if (L[j] < loAll) loAll = L[j]; }
  const pos250 = (hiAll > loAll) ? Math.round(((lastC - loAll) / (hiAll - loAll) * 100.0)) : 50;
  const lastBbi = bbi[n - 1];
  const aboveLife = lastBbi != null ? (lastC >= lastBbi * 0.998) : true;
  const dipPx = Math.round(lastC * 0.985 * 100) / 100;
  const stopPx = Math.round(dipPx * 0.955 * 100) / 100;

  const chartObj = {
    dates: datesOut, ohlc: ohlcOut, ma5: ma5Out, life: lifeOut, brk_line: brkOut,
    ma60: ma60Out, up_rail: upOut, dn_rail: dnOut, c1_marks: c1Marks,
    c2_bars: c2Bars, c2_ma: c2MaOut, c2_marks: c2Marks,
    l_rows: lRows, c4_pos: c4Pos, c4_neg: c4Neg, c4_er: c4Er, squeeze: sqzOut,
    _local_ts: Date.now(),
  };

  return {
    chart: chartObj,
    metrics: {
      tech_date: D[n - 1],
      tech_ts: getBjPartsNow().fullStr,
      tech_close: r2(lastC),
      lights: lastLights,
      scr: scrEst,
      winner: winnerEst,
      bot_support: botSupEst,
      box_amp20: boxAmp20,
      gain60: gain60,
      pos_250: pos250,
      c1_cmd: `${aboveLife ? "【生命线上】" : "【破防线下】"} 生命线${r2(lastBbi) || "-"} · 本地增量实时算`,
      c2_top: `本地估算资金 ${zjFlow[n - 1] >= 0 ? "+" : ""}${zjFlow[n - 1]}`,
      c2_bot: `均线 ${r2(zjMa[n - 1])} ｜ 获利盘约 ${winnerEst}%（以老王明暗盘为准）`,
      c3_top: `${lastLights} / 6 灯亮（${lastLights >= 5 ? "多头占优" : (lastLights >= 3 ? "震荡博弈" : "偏弱蓄势")}）`,
      c3_bot: `6灯：大势/多空/量能/承接/动能/拐点（本地实时重算）`,
      c4_top: `绿吸 ${dipPx.toFixed(2)} ｜ 防针损(-4.5%) ${stopPx.toFixed(2)}`,
      c4_bot: `${lastPosTag ? `✨ 今日信号【${lastPosTag}】` : (lastNegTag ? `⚠️ 今日风控【${lastNegTag}】` : "今日结构平稳")} · 20日箱幅 ${boxAmp20 ?? "-"}%`,
      lastPosTag, lastNegTag, lastNegReason, dipPx, stopPx,
    }
  };
}

async function runLocalFourChartsForCode(code, opts={}) {
  const cStr = String(code || "").trim();
  if (!cStr) return false;
  const s = (STATE.rows || []).find(x => String(x.code).trim() === cStr);
  if (!s) return false;
  const [histBars, shBullMap] = await Promise.all([
    fetchDailyKlineLocal(cStr, Boolean(opts.forceHist)),
    fetchShBullMapLocal(),
  ]);
  if (!histBars) return false;
  const out = computeLocalFourCharts(cStr, histBars, s, shBullMap);
  if (!out) return false;

  CHARTS_MAP[cStr] = out.chart;
  CHARTS_LOADED = true;
  const m = out.metrics;
  const wasPending = isStockPendingCalc(s);
  const preserveBackendSignal = (!wasPending && !isRowStaleTech(s) && normalizePoolTypeJs(s.pool_type) !== "DIAG");
  s.tech_date = m.tech_date;
  s.tech_ts = m.tech_ts;
  s.tech_close = m.tech_close;
  s.lights = m.lights;
  if (wasPending || s.scr == null) s.scr = m.scr;
  if (wasPending || s.winner == null) s.winner = m.winner;
  if (wasPending || s.bot_support == null) s.bot_support = m.bot_support;
  if (wasPending || s.box_amp20 == null) s.box_amp20 = m.box_amp20;
  if (wasPending || s.gain60 == null) s.gain60 = m.gain60;
  if (wasPending || s.pos_250 == null) s.pos_250 = m.pos_250;
  s.c1_cmd = m.c1_cmd;
  s.c2_top = m.c2_top; s.c2_bot = m.c2_bot;
  s.c3_top = m.c3_top; s.c3_bot = m.c3_bot;
  s.c4_top = m.c4_top; s.c4_bot = m.c4_bot;
  s.need_calc = false;
  if (m.lastNegTag && !preserveBackendSignal) {
    s.bad_red_tags = Array.from(new Set((Array.isArray(s.bad_red_tags) ? s.bad_red_tags : []).concat([m.lastNegTag])));
    if (m.lastNegReason) s.bad_red_reasons = Array.from(new Set((Array.isArray(s.bad_red_reasons) ? s.bad_red_reasons : []).concat([m.lastNegReason])));
    s.has_fatal_risk = true;
  }
  if (!preserveBackendSignal) {
    s.zones = Object.assign({}, s.zones || {}, {
      dip_px: m.dipPx, stop_line: m.stopPx,
      buy_lo: Math.round(m.dipPx * 0.992 * 100) / 100,
      buy_hi: Math.round(m.dipPx * 1.006 * 100) / 100,
      sell_lo: Math.round(m.dipPx * 1.035 * 100) / 100,
      sell_hi: Math.round(m.dipPx * 1.060 * 100) / 100,
    });
    s.hit_summary = m.lastPosTag ? `本地识别[${m.lastPosTag}] · ${m.lights}灯亮` : (m.lastNegTag ? `⚠️红牌[${m.lastNegTag}] · ${m.lights}灯亮` : `本地实时体检 · ${m.lights}灯亮`);
    s.v98_tag = `本地秒算 · ${m.lights}灯亮`;
  }
  s.health_score = calcContinuousHealthScoreJs(s);
  if (wasPending || Number(s.focus_score || 0) === 0) {
    s.focus_score = s.health_score;
  }
  saveLocalCalcEntry(cStr, s);
  if (!opts.skipPersist) schedulePersistLocalCalc();
  if (!opts.skipRender) {
    recomputeAndSortAll();
    if (!isAnyInputModalOpen()) renderTable();
    if (OPEN_CHART_CODE === cStr) {
      renderUnifiedFourCharts(s, CHARTS_MAP[cStr]);
      const topEl = document.getElementById("csTopDiagContainer");
      if (topEl) topEl.innerHTML = buildUnifiedTopSummaryHtml(s);
      const detEl = document.getElementById("csDetailFoldContainer");
      if (detEl) detEl.innerHTML = buildUnifiedDetailFoldHtml(s, Boolean(document.getElementById("csFoldDetail") && document.getElementById("csFoldDetail").open));
    }
  }
  return true;
}

async function runLocalFourChartsBatch(codes, forceHist=false) {
  const list = Array.from(new Set((codes || []).map(c => String(c).trim()).filter(Boolean)));
  if (!list.length) return 0;
  let idx = 0, okCnt = 0;
  const worker = async () => {
    while (idx < list.length) {
      const c = list[idx++];
      if (await runLocalFourChartsForCode(c, { forceHist, skipRender: true, skipPersist: true })) okCnt++;
    }
  };
  await Promise.all(Array.from({ length: Math.min(4, list.length) }, worker));
  if (okCnt > 0) {
    schedulePersistLocalCalc();
    recomputeAndSortAll();
    if (!isAnyInputModalOpen()) renderTable();
    if (OPEN_CHART_CODE && list.includes(OPEN_CHART_CODE)) {
      const sOpen = (STATE.rows || []).find(x => String(x.code).trim() === OPEN_CHART_CODE);
      if (sOpen && CHARTS_MAP[OPEN_CHART_CODE]) {
        renderUnifiedFourCharts(sOpen, CHARTS_MAP[OPEN_CHART_CODE]);
        const topEl = document.getElementById("csTopDiagContainer");
        if (topEl) topEl.innerHTML = buildUnifiedTopSummaryHtml(sOpen);
      }
    }
  }
  return okCnt;
}

function getZoomMetaInfo(chartKey, s) {
  if (chartKey === "fs") return { title: `📈 当日实时分时 — ${s.name}(${s.code})`, sub: "水上红色 · 水下绿色 · 虚线昨收基准 · 黄线分时均价（到达低吸/卖半/锁利/止损才打标）", bot: "点/滑任意分钟看精确分时数据；点顶部、底部或左右浮标退出放大" };
  if (chartKey === "c1") return { title: `图1·主图 — ${s.name}(${s.code})`, sub: s.c1_cmd || "-", bot: "点/滑任意K线看每日开盘/收盘/均线；点顶部、底部或左右浮标退出放大" };
  if (chartKey === "c4") return { title: `图2·结构雷达 — ${s.name}(${s.code})`, sub: `${s.c4_top || "-"} [紫线=趋势效率 · 金点=缩量压紧]`, bot: s.c4_bot || "点此退出放大" };
  if (chartKey === "c2") return { title: `图3·估算资金 — ${s.name}(${s.code})`, sub: `${s.c2_top || "-"}（筹峰${s.scr ?? "-"} · 底峰${s.bot_support ?? "-"}%）`, bot: s.c2_bot || "点此退出放大" };
  return { title: `图4·六灯体检 — ${s.name}(${s.code})`, sub: s.c3_top || "-", bot: s.c3_bot || "点此退出放大" };
}

function disposeZoomChart() {
  if (ZOOM_CHART_INST) { try { ZOOM_CHART_INST.dispose(); } catch (_) {} ZOOM_CHART_INST = null; }
}

function openChartZoom(chartKey) {
  if (Date.now() - ZOOM_TOGGLE_TS < 260) return;
  if (!OPEN_CHART_CODE) return;
  const s = (STATE.rows || []).find(x => String(x.code).trim() === OPEN_CHART_CODE);
  if (!s || typeof echarts === "undefined") return;
  let opt = null;
  if (chartKey === "fs") {
    const cachedFs = INTRADAY_DATA_CACHE[OPEN_CHART_CODE];
    if (!cachedFs || !cachedFs.data) return;
    const pa = s._pa || evaluatePriceAction(s, getLiveTimeContext());
    opt = buildIntradayChartOption(s, cachedFs.data, pa, true).option;
  } else {
    const d = CHARTS_MAP[OPEN_CHART_CODE];
    if (!d) return;
    opt = buildSingleChartOption(chartKey, s, d, true);
  }
  ZOOM_TOGGLE_TS = Date.now();
  ZOOM_OPEN_KEY = chartKey;
  const info = getZoomMetaInfo(chartKey, s);
  document.getElementById("czTitle").textContent = info.title;
  document.getElementById("czSub").textContent = info.sub;
  document.getElementById("czBot").textContent = info.bot;
  document.getElementById("chartZoomModal").classList.add("show");
  setTimeout(() => {
    disposeZoomChart();
    const dom = document.getElementById("chZoom");
    if (!dom) return;
    ZOOM_CHART_INST = echarts.init(dom);
    ZOOM_CHART_INST.setOption(opt);
  }, 40);
}

function closeChartZoom() {
  if (Date.now() - ZOOM_TOGGLE_TS < 260) return;
  ZOOM_TOGGLE_TS = Date.now();
  ZOOM_OPEN_KEY = "";
  disposeZoomChart();
  const el = document.getElementById("chartZoomModal");
  if (el) el.classList.remove("show");
}

function renderUnifiedFourCharts(s, chartData) {
  disposeCharts();
  const cStr = String(s.code).trim();
  const box = document.getElementById("csChartsWrap");
  if (!box) return;
  if (!chartData) {
    const inBatch = Array.isArray(MODAL_NAV_CODES) && MODAL_NAV_CODES.length > 1 && MODAL_NAV_CODES.includes(cStr);
    box.innerHTML = `<div class="pane-box" style="padding:20px;text-align:center;color:#94a3b8;line-height:1.8;">暂未加载到日K四联图，点下方按钮 0.3 秒本地直算：<br><div style="display:flex;justify-content:center;gap:8px;flex-wrap:wrap;margin-top:10px;"><button class="btn btn-primary" onclick="smartRefreshOrCalcModal('${esc(cStr)}', false)">⚡ 0.3秒本地秒算四联图</button><button class="btn btn-teal" onclick="triggerSingleStockRecalc('${esc(cStr)}','${esc(s.name)}')">☁️ 云端完整重算</button></div></div>`;
    return;
  }
  if (typeof echarts === "undefined") {
    box.innerHTML = `<div class="pane-box" style="padding:20px;text-align:center;color:#f87171;">图表库加载中，请稍等2秒后点「🔄 重拉四图」</div>`;
    return;
  }
  const z4 = getLiveZones(s);
  const c4TopLive = z4.is_prep
    ? `箱顶点火 ${z4.trigger_price.toFixed(2)} ｜ 箱底淘汰 ${z4.box_floor.toFixed(2)}`
    : `绿吸 ${z4.dip_px.toFixed(2)} ｜ 防针损(-4.5%) ${z4.stop_line.toFixed(2)} ｜ 卖10锁 ${z4.sell_hi.toFixed(2)}`;
  box.innerHTML = `
    <div class="charts-grid-2x2">
      <div class="pane-box" id="paneBoxC1"><div class="pane-hd-row"><div class="pane-txt" style="color:#ffd60a"><b>图1·日K主图：</b>${esc(s.c1_cmd || "-")}</div><span class="pane-zoom-tag" data-html2canvas-ignore="true">🔍放大</span></div><div id="ch1" class="c-main"></div></div>
      <div class="pane-box" id="paneBoxC4"><div class="pane-hd-row"><div class="pane-txt" style="color:#ffd60a"><b>图2·结构雷达：</b>${esc(c4TopLive)}</div><span class="pane-zoom-tag" data-html2canvas-ignore="true">🔍放大</span></div><div id="ch4" class="c-rad"></div><div class="pane-bot" style="color:#64d2ff">${esc(s.c4_bot || "-")}</div></div>
      <div class="pane-box" id="paneBoxC2"><div class="pane-hd-row"><div class="pane-txt" style="color:#ff8a80"><b>图3·估算资金：</b>${esc(s.c2_top || "-")}（筹峰${s.scr ?? "-"}·底峰${s.bot_support ?? "-"}%）</div><span class="pane-zoom-tag" data-html2canvas-ignore="true">🔍放大</span></div><div id="ch2" class="c-sub"></div><div class="pane-bot" style="color:#ffd60a">${esc(s.c2_bot || "-")}</div></div>
      <div class="pane-box" id="paneBoxC3"><div class="pane-hd-row"><div class="pane-txt" style="color:#ff8a80"><b>图4·六灯体检：</b>${esc(s.c3_top || "-")}</div><span class="pane-zoom-tag" data-html2canvas-ignore="true">🔍放大</span></div><div id="ch3" class="c-lights"></div><div class="pane-bot" style="color:#ffd60a">${esc(s.c3_bot || "-")}</div></div>
    </div>
  `;
  const d = chartData;
  const c1 = echarts.init(document.getElementById("ch1"));
  c1.setOption(buildSingleChartOption("c1", s, d, false));
  const c4 = echarts.init(document.getElementById("ch4"));
  c4.setOption(buildSingleChartOption("c4", s, d, false));
  const c2 = echarts.init(document.getElementById("ch2"));
  c2.setOption(buildSingleChartOption("c2", s, d, false));
  const c3 = echarts.init(document.getElementById("ch3"));
  c3.setOption(buildSingleChartOption("c3", s, d, false));
  ACTIVE_CHARTS = [c1, c4, c2, c3];
  // 小图刻意不连接 tooltip，保持视觉极度清爽；点击任意小图直接高清放大后才开启K线数据框
  bindSmartTap(document.getElementById("paneBoxC1"), () => openChartZoom("c1"));
  bindSmartTap(document.getElementById("paneBoxC4"), () => openChartZoom("c4"));
  bindSmartTap(document.getElementById("paneBoxC2"), () => openChartZoom("c2"));
  bindSmartTap(document.getElementById("paneBoxC3"), () => openChartZoom("c3"));
}

function disposeCharts() {
  ACTIVE_CHARTS.forEach(c => { try { c.dispose(); } catch (_) {} });
  ACTIVE_CHARTS = [];
  if (INTRADAY_CHART_INST) { try { INTRADAY_CHART_INST.dispose(); } catch (_) {} INTRADAY_CHART_INST = null; }
}
function closeChartModal() {
  ZOOM_OPEN_KEY = "";
  disposeZoomChart();
  closeProfileModal();
  const zm = document.getElementById("chartZoomModal");
  if (zm) zm.classList.remove("show");
  OPEN_CHART_CODE = null;
  PROTECT_MODAL_CODE = "";
  saveReturnModalCode("");
  disposeCharts();
  document.getElementById("chartModal").classList.remove("show");
}
function switchModalTab(tab) { MODAL_TAB = tab; if (OPEN_CHART_CODE) openStockModal(OPEN_CHART_CODE, tab); }
function openFourCharts(code) {
  const cStr = String(code || "").trim();
  const vis = getVisibleRows().map(r => String(r.code).trim()).filter(Boolean);
  MODAL_NAV_CODES = vis.includes(cStr) ? vis : [cStr];
  MODAL_NAV_TITLE = TAB_TITLE_MAP[VIEW_TAB] || "📋 当前列表";
  openStockModal(cStr, "charts");
}
function openBriefModal(code) {
  const cStr = String(code || "").trim();
  const vis = getVisibleRows().map(r => String(r.code).trim()).filter(Boolean);
  MODAL_NAV_CODES = vis.includes(cStr) ? vis : [cStr];
  MODAL_NAV_TITLE = TAB_TITLE_MAP[VIEW_TAB] || "📋 当前列表";
  openStockModal(cStr, "brief");
}
async function reloadModalChartsNow(code) {
  const cStr = String(code || "").trim();
  showGlobalRefresh(`🔄 正在直连云端强刷 ${cStr} 最新分时与四联图...`, "fast", 0, false);
  await Promise.all([ensureChartsLoaded(true, cStr), fetchIntradayMinuteData(cStr, true)]);
  refreshSingleQuote(cStr);
  if (OPEN_CHART_CODE === cStr) openStockModal(cStr, "charts");
  showGlobalRefresh(`✅ ${cStr} 分时与四联图已强刷完成！`, "done", 3000, false);
}
function updateOpenModalLiveDom() {
  if (!OPEN_CHART_CODE) return;
  const cStr = OPEN_CHART_CODE;
  const s = (STATE.rows || []).find(x => String(x.code).trim() === cStr);
  if (!s) return;
  const modalEl = document.getElementById("chartModal");
  const prevScroll = modalEl ? modalEl.scrollTop : 0;
  const foldEl = document.getElementById("csFoldDetail");
  const foldWasOpen = Boolean(foldEl && foldEl.open);
  const pct = Number(s.change_pct || 0);
  const priceEl = document.getElementById("csLivePrice");
  if (priceEl) { priceEl.style.color = pct >= 0 ? "#ff453a" : "#30d158"; priceEl.textContent = `${Number(s.price || 0).toFixed(2)} (${pct >= 0 ? "+" : ""}${pct.toFixed(2)}%)`; }
  const topEl = document.getElementById("csTopDiagContainer");
  if (topEl) topEl.innerHTML = buildUnifiedTopSummaryHtml(s);
  const detEl = document.getElementById("csDetailFoldContainer");
  if (detEl) detEl.innerHTML = buildUnifiedDetailFoldHtml(s, foldWasOpen);
  if (KLINE_HIST_CACHE[cStr] && KLINE_HIST_CACHE[cStr].bars) {
    const incOut = computeLocalFourCharts(cStr, KLINE_HIST_CACHE[cStr].bars, s, SH_BULL_MAP_LOCAL);
    if (incOut && incOut.chart) {
      CHARTS_MAP[cStr] = incOut.chart;
      renderUnifiedFourCharts(s, incOut.chart);
    }
  } else if (ACTIVE_CHARTS[0] && CHARTS_MAP[cStr]) {
    try { ACTIVE_CHARTS[0].setOption({ series: [{ name: "当日行情", data: sliceChartData(CHARTS_MAP[cStr], 42).ohlc }] }); } catch (_) {}
  }
  if (ZOOM_CHART_INST && ZOOM_OPEN_KEY === "c1" && CHARTS_MAP[cStr]) {
    try { ZOOM_CHART_INST.setOption({ series: [{ name: "当日行情", data: CHARTS_MAP[cStr].ohlc }] }); } catch (_) {}
  }
  fetchIntradayMinuteData(cStr, true).then(fsData => {
    if (OPEN_CHART_CODE === cStr && fsData) {
      renderIntradaySection(s, fsData);
      if (ZOOM_CHART_INST && ZOOM_OPEN_KEY === "fs") {
        try {
          const pa = s._pa || evaluatePriceAction(s, getLiveTimeContext());
          ZOOM_CHART_INST.setOption(buildIntradayChartOption(s, fsData, pa, true).option);
        } catch (_) {}
      }
    }
  });
  if (modalEl) modalEl.scrollTop = prevScroll;
}
async function openStockModal(code, tab="brief") {
  const cStr = String(code).trim();
  let s = (STATE.rows || []).find(x => String(x.code).trim() === cStr);
  if (!s) {
    // 若当前内存里刚被重算覆盖或代码稍迟同步，尝试从全池/本地缓存抢救或拉取基础行情
    const savedBatch = loadSmartBatchState();
    if (savedBatch && savedBatch.codes.includes(cStr)) {
      const today = getEffectiveTradeDate() || getBjPartsNow().dateStr;
      s = {
        code: cStr, name: cStr, group: "一键智选", source: "smart",
        added_date: today, tech_date: STATE.tech_date || today,
        pool_type: "DIAG", v98_tag: "一键智选·待点计算", hit_summary: "⏳ 待点计算",
        price: 0, change_pct: 0, hsl: 0, focus_score: 0, rank_score: 0, need_calc: true,
        zones: { dip_px: 0, stop_line: 0, buy_lo: 0, buy_hi: 0, sell_lo: 0, sell_hi: 0 },
      };
      STATE.rows = STATE.rows || [];
      STATE.rows.unshift(s);
    } else {
      return;
    }
  }
  OPEN_CHART_CODE = cStr; MODAL_TAB = "unified";
  // V16.0 严格按当前页签隔离顶部切换栏（绝不把预备池/自选/持仓17只乱串在一起！）
  if (!Array.isArray(MODAL_NAV_CODES) || !MODAL_NAV_CODES.length || !MODAL_NAV_CODES.includes(cStr)) {
    const visC = getVisibleRows().map(x => String(x.code).trim()).filter(Boolean);
    MODAL_NAV_CODES = visC.includes(cStr) ? visC : [cStr];
    MODAL_NAV_TITLE = TAB_TITLE_MAP[VIEW_TAB] || "📋 当前列表";
  }
  const pct = Number(s.change_pct || 0), pctColor = pct >= 0 ? "#ff453a" : "#30d158";
  const topMark = s.buy_rank ? ` 🥇精选${s.buy_rank}` : (s.dragon_rank ? ` 🚀龙${s.dragon_rank}` : "");
  const indTxt = s.real_industry ? ` ｜ ${esc(s.real_industry)}` : "";
  // 去掉顶部关闭按钮，仅保留左右两边随屏幕滑动居中的悬浮关闭按钮
  const headHtml = `
    <div class="cs-head">
      <div>
        <div class="cs-title">${esc(s.code)} ${esc(s.name)}${topMark} <span id="csLivePrice" style="color:${pctColor};margin-left:6px;">${Number(s.price||0).toFixed(2)} (${pct>=0?'+':''}${pct.toFixed(2)}%)</span></div>
        <div class="cs-sub">${esc(s.v98_tag || "")}${indTxt} ｜ ${s.mv || "-"}亿 ｜ 图日 ${esc(s.tech_date || STATE.tech_date || "-")}</div>
      </div>
    </div>
    ${(Array.isArray(MODAL_NAV_CODES) && MODAL_NAV_CODES.length >= 1 && MODAL_NAV_CODES.includes(cStr)) ? `<div class="diag-batch-bar" data-html2canvas-ignore="true"><span>${esc(MODAL_NAV_TITLE || "🩺 一键智选")} 共 <b>${MODAL_NAV_CODES.length}</b> 只（点名称切换）：</span>${MODAL_NAV_CODES.map(bc => {
      const br = (STATE.rows || []).find(x => String(x.code).trim() === bc);
      let scStr = "";
      if (br) {
        if (isRowHold(br) && br._hold) scStr = ` ${br._hold.pnl >= 0 ? "+" : ""}${br._hold.pnl.toFixed(1)}%`;
        else if (isT1DipWatchRow(br)) scStr = ` 昨${getT1FrozenScoreJs(br)}分`;
        else if (normalizePoolTypeJs(br.pool_type) === "COIL_PREP") scStr = " ·预备";
        else if (isStockPendingCalc(br)) scStr = " ·待算";
        else if (br.rank_score != null) scStr = ` ${br.rank_score}分`;
      }
      const bLbl = br ? `${br.name}${scStr}` : bc;
      return `<button class="diag-batch-pill ${bc === cStr ? 'active' : ''}" onclick="openStockModal('${esc(bc)}', 'brief')">${esc(bLbl)}</button>`;
    }).join("")}<button class="diag-add-pill" onclick="openDiagnoseModal('text')">➕ 继续加股</button></div>` : ""}
  `;
  disposeCharts();
  document.getElementById("chartSheet").innerHTML = headHtml
    + `<div id="csTopDiagContainer">${buildUnifiedTopSummaryHtml(s)}</div>`
    + `<div id="csIntradayWrap"><div class="intraday-box" style="padding:18px;text-align:center;color:#94a3b8;font-size:12px;">⏳ 正在拉取当日实时分时走势（水上红 / 水下绿）...</div></div>`
    + `<div class="chart-sec-hd"><span>📊 一主三副四联图（小图不弹白框 · 点任意图放大后看K线详情）</span><span style="font-size:10.5px;color:#64748b;">大屏2×2 · 小屏竖排</span></div>`
    + `<div id="csChartsWrap"><div class="pane-box" style="padding:24px;text-align:center;color:#94a3b8;">⏳ 正在直连拉取四联图数据包...</div></div>`
    + `<div id="csDetailFoldContainer">${buildUnifiedDetailFoldHtml(s, false)}</div>` + `<div class="shot-wm">V15.8 主板量化诊断 · ${esc(s.name)}(${esc(s.code)}) · 生成时间 ${esc(getBjPartsNow().fullStr)}</div>`;
  document.getElementById("chartModal").classList.add("show");

  // 并发拉取：1) 实时板块/概念/公司简介；2) 当日实时分时图；3) 四联图历史包
  fetchStockProfileLive(cStr, false).then(prof => {
    if (OPEN_CHART_CODE === cStr && prof) {
      const pb = document.getElementById(`csProfileBar_${cStr}`);
      if (pb) {
        const indS = (prof && prof.ind) || s.real_industry || "主板";
        const conS = (prof && Array.isArray(prof.concepts)) ? prof.concepts.slice(0, 3).join(" · ") : "";
        pb.innerHTML = `<span class="prof-ind-chip">${esc(indS)}</span>${conS ? `<span>${esc(conS)}</span>` : ""}<button type="button" class="prof-more-btn" data-html2canvas-ignore="true" onclick="openProfileModal('${esc(cStr)}')">📖 概念/简介 ▸</button>`;
      }
    }
  });
  fetchIntradayMinuteData(cStr, false).then(fsData => {
    if (OPEN_CHART_CODE === cStr) renderIntradaySection(s, fsData);
  });

  if (!CHARTS_LOADED) {
    await ensureChartsLoaded(false, cStr);
    if (OPEN_CHART_CODE !== cStr) return;
  }
  // V16.0 本地0.2秒自愈：无四图、刚诊股未算、或跨日图旧时，手机本地立刻直拉日K并重算四联图！
  if (!CHARTS_MAP[cStr] || isStockPendingCalc(s) || isRowStaleTech(s)) {
    const cwLoading = document.getElementById("csChartsWrap");
    if (cwLoading) cwLoading.innerHTML = `<div class="pane-box" style="padding:20px;text-align:center;color:#38bdf8;font-weight:700;">⚡ 手机本地 0.3 秒直算四联图与6灯体检中...</div>`;
    await runLocalFourChartsForCode(cStr, { forceHist: false, skipRender: false });
    if (OPEN_CHART_CODE !== cStr) return;
  }
  setTimeout(() => {
    if (OPEN_CHART_CODE !== cStr) return;
    renderUnifiedFourCharts(s, CHARTS_MAP[cStr]);
    const topAfterCh = document.getElementById("csTopDiagContainer");
    if (topAfterCh && OPEN_CHART_CODE === cStr) topAfterCh.innerHTML = buildUnifiedTopSummaryHtml(s);
    if (tab === "charts") {
      const cw = document.getElementById("csIntradayWrap") || document.getElementById("csChartsWrap");
      if (cw && cw.scrollIntoView) cw.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  }, 40);
}
function getPrefix(code) { return (code.startsWith("6") || code.startsWith("9")) ? "sh" : ((code.startsWith("0") || code.startsWith("3")) ? "sz" : "bj"); }
function getCushionInfo(r) {
  const bs = r.bot_support != null ? Number(r.bot_support) : null;
  const scr = r.scr != null ? Number(r.scr) : null;
  const p250 = r.pos_250 != null ? Number(r.pos_250) : null;
  const g60 = r.gain60 != null ? Number(r.gain60) : null;
  if (bs == null && scr == null) return { cls: "thin", shortTxt: "垫--", detailTxt: "底峰/筹峰待算" };
  const bsVal = bs != null ? bs : 0;
  const scrVal = scr != null ? scr : 20;
  const highRisk = (p250 != null && p250 >= 78) || (g60 != null && g60 >= 55);
  if (highRisk && bsVal < 22) {
    return { cls: "weak", shortTxt: `高位薄垫`, detailTxt: `高位${p250 != null ? p250.toFixed(0) + "%分位" : ""}·底${bsVal.toFixed(0)}%` };
  }
  if (bsVal >= 25 && scrVal <= 15) {
    return { cls: "thick", shortTxt: `厚垫·底${bsVal.toFixed(0)}%`, detailTxt: `厚底${bsVal.toFixed(0)}%·峰${scrVal.toFixed(1)}` };
  }
  if (bsVal >= 15 || scrVal <= 16) {
    return { cls: "mid", shortTxt: `中垫·底${bsVal.toFixed(0)}%`, detailTxt: `中垫${bsVal.toFixed(0)}%·峰${scrVal.toFixed(1)}` };
  }
  return { cls: "thin", shortTxt: `薄垫·底${bsVal.toFixed(0)}%`, detailTxt: `薄垫${bsVal.toFixed(0)}%·峰${scrVal.toFixed(1)}` };
}

function buildCompactRowBadges(r) {
  // 全部提示标签统一放到代码下方，纯中文极简扁平样式、绝不挤占名称、绝不折行
  const chips = [];
  if (HIGH_WIN_MODE && r.hw_rank === 1) chips.push(`<span class="tag-chip hw-top1">🥇高胜率首选</span>`);
  else if (HIGH_WIN_MODE && r.hw_rank === 2) chips.push(`<span class="tag-chip hw-top2">🥈高胜率次选</span>`);
  else if (r.buy_rank) chips.push(`<span class="tag-chip gold">精选${r.buy_rank}</span>`);
  else if (r.dragon_rank) chips.push(`<span class="tag-chip rose">龙${r.dragon_rank}</span>`);
  else if (isRowHold(r)) {
    const hc = r._hold && r._hold.level === "danger" ? "red" : (r._hold && r._hold.level === "profit" ? "gold" : "blue");
    const pnlTxt = r._hold ? `${r._hold.pnl >= 0 ? "+" : ""}${r._hold.pnl.toFixed(1)}%` : "持仓";
    chips.push(`<span class="tag-chip ${hc}">持 ${pnlTxt}</span>`);
  } else if (isT1DipWatchRow(r)) {
    chips.push(`<span class="tag-chip teal">T+1守护</span>`);
  }

  const cInfo = getCushionInfo(r);
  if (r.bot_support != null || r.scr != null) {
    chips.push(`<span class="cush-chip ${cInfo.cls}">${esc(cInfo.shortTxt)}</span>`);
  }

  const rPtB = normalizePoolTypeJs(r.pool_type);
  const rkBadgeSc = isT1DipWatchRow(r) ? getT1FrozenScoreJs(r) : Number(r.rank_score ?? r.focus_score ?? 0);
  const isV17CoreFor90 = Boolean(r._v17 && (r._v17.tier === "S" || r._v17.tier === "A"));
  if (isV17CoreFor90 && !r.is_loss && !r.has_fatal_risk && rkBadgeSc >= 90) {
    if (isLwVerifiedForTop90Js(r) || (isT1DipWatchRow(r) && isVerifiedLwPassJs(r, true))) chips.push(`<span class="tag-chip gold">🏆90+入池</span>`);
    else chips.push(`<span class="tag-chip orange">90+待验</span>`);
  }
  if (r.is_loss) chips.push(`<span class="tag-chip red">亏损</span>`);

  const hf = r._hub || {};
  if (r._newsAlert && r._newsAlert.kind === "black_swan") chips.push(`<span class="tag-chip dark-red">🦢黑天鹅</span>`);
  else if (r._newsAlert && r._newsAlert.kind === "catalyst") chips.push(`<span class="tag-chip green">🔥利好催化</span>`);
  if (r._annMine && r._annMine.hit) chips.push(`<span class="tag-chip dark-red">公告雷</span>`);
  else if (hf.secStatus === "bot") chips.push(`<span class="tag-chip red">失血</span>`);
  else if (hf.secStatus === "top") chips.push(`<span class="tag-chip green">主线</span>`);
  else if (hf.clusterCnt >= 2) chips.push(`<span class="tag-chip green">抱团×${hf.clusterCnt}</span>`);

  return { subHtml: chips.slice(0, 3).join("") };
}

function buildLiveZoneVerdictPill(r, pa) {
  const u = getUnifiedStockVerdictJs(r);
  return `<span class="zone-act-pill ${u.pillCls}">${esc(u.pillText)}</span>`;
}

function renderTable() {
  const allRows = STATE.rows || [];
  let holdCnt = 0, t1Cnt = 0, t0Cnt = 0, smartManualCnt = 0, drawerCnt = 0;
  const urgentAlarms = [];
  allRows.forEach(r => {
    if (isRowHold(r)) {
      holdCnt++;
      if (r._hold && (r._hold.level === "danger" || r._hold.level === "profit")) urgentAlarms.push(`${r.name}(${r.code})：${r._hold.label}（盈亏 ${r._hold.pnl >= 0 ? "+" : ""}${r._hold.pnl.toFixed(1)}%）`);
    } else if (isRowT1Buy(r)) t1Cnt++;
    else if (isRowT0New(r)) t0Cnt++;
    else if (isRowManualOrSmart(r)) smartManualCnt++;
    else if (isRowDrawer(r)) drawerCnt++;
  });
  const alarmEl = document.getElementById("holdAlarmBar");
  if (urgentAlarms.length) { alarmEl.innerHTML = `🔔 <b>V17.2 持仓实时报警：</b><br>` + urgentAlarms.map(x => `• ${esc(x)}`).join("<br>"); alarmEl.className = "hold-alarm show"; }
  else alarmEl.className = "hold-alarm";

  const visRows = getVisibleRows();
  const htmlList = visRows.map(r => {
    const codeStr = String(r.code).trim(), pt = normalizePoolTypeJs(r.pool_type), sig = r.signal || "❌ 踢出·非双梯队";
    let rowCls = "row-normal";
    if (pt === "COIL_PREP") rowCls = "row-prep";
    else if (sig.includes("📦")) rowCls = "row-box";
    else if (sig.includes("🚀")) rowCls = "row-dragon";
    else if (sig.includes("🏆") || sig.includes("🔥") || sig.includes("✅")) rowCls = "row-green";
    else if (sig.includes("🟠")) rowCls = "row-orange";
    else if (sig.includes("⏳") || sig.includes("⚠️") || sig.includes("🔔")) rowCls = "row-blue";
    else if (sig.includes("📌") || sig.includes("💼")) rowCls = "row-manual";
    else if (sig.includes("❌") || sig.includes("🚨") || sig.includes("🚫")) rowCls = "row-red";

    const chg = Number(r.change_pct || 0), chgCls = chg > 0 ? "up" : (chg < 0 ? "down" : "");
    const indLabel = (r.real_industry || (r.peer_name || r.hy_name || "主板").replace("(精准)", "")).slice(0, 6);
    const { subHtml } = buildCompactRowBadges(r);

    const isPendCalc = isStockPendingCalc(r);
    const minTot = Number(r.min_total_score || POOL_MIN_TOTAL_SCORE[pt] || 0), rkSc = Number(r.rank_score ?? r.focus_score ?? 0);
    let scCls = "", scDisp = String(rkSc);
    if (isRowHold(r) && r._hold) {
      scCls = r._hold.pnl >= 0 ? "pnl-up" : "pnl-dn";
      scDisp = `${r._hold.pnl >= 0 ? "+" : ""}${r._hold.pnl.toFixed(1)}%`;
    } else if (isT1DipWatchRow(r)) {
      scCls = "t1-lock";
      scDisp = `昨${getT1FrozenScoreJs(r)}`;
    } else if (pt === "COIL_PREP") {
      const zP = (r._pa && r._pa.z) ? r._pa.z : getLiveZones(r);
      const pxP = Number(r.price || 0);
      const distP = (pxP > 0 && zP.trigger_price > 0) ? ((zP.trigger_price - pxP) / pxP * 100).toFixed(1) : "";
      scCls = "prep-dist";
      scDisp = distP ? `差${distP}%` : "预备";
    } else if (isPendCalc) {
      scCls = "pending"; scDisp = "待算";
    } else {
      scCls = rkSc >= 90 ? "s90" : ((minTot > 0 && rkSc < minTot) ? "low" : "");
      scDisp = String(rkSc);
    }

    // 第 2 列：命中信号 + 现价/涨幅·换手
    const hitSum = isPendCalc ? "⏳ 待点计算 · 可先看分时" : formatHitSummaryJs(r);
    const sigCls = hitSum.includes("红牌") ? "bad" : (V156_ELITE_POOLS.includes(pt) || pt === "DRAGON" ? "hit" : "");
    const hslVal = Number(r.hsl || 0);
    const pxNum = Number(r.price || 0);
    const sigPriceCell = `<span class="sig-line ${sigCls}">${esc(hitSum)}</span><div><span class="px-main">${pxNum.toFixed(2)}</span><span class="px-sub ${chgCls}">${chg >= 0 ? "+" : ""}${chg.toFixed(2)}%</span></div><span class="sub" style="max-width:none;">换手 ${hslVal.toFixed(1)}%</span>`;

    // 第 3 列：实时裁决 + 当前价位所处区间（直接明示：立马买 / 等回踩 / 观望 / 要卖了）+ 买卖止损价
    const pa = r._pa || evaluatePriceAction(r, getLiveTimeContext()), z = pa.z;
    const liveZonePill = buildLiveZoneVerdictPill(r, pa);
    const cInfoRow = getCushionInfo(r);
    const shortSig = r._hold ? r._hold.label : `${sig} · ${cInfoRow.detailTxt}`;
    const priceGuide = (isRowHold(r) && Number(r.hold_cost || 0) > 0)
      ? (() => {
          const hc = Number(r.hold_cost);
          return `<span class="z-pill z-prep">本${hc.toFixed(2)}</span> <span style="color:#b91c1c;font-weight:700;font-size:11px;">损${(hc * 0.955).toFixed(2)}</span> <span style="color:#15803d;font-weight:700;font-size:11px;">卖7半:${(hc * 1.030).toFixed(2)} / 满T+5清</span>`;
        })()
      : (pt === "COIL_PREP"
        ? `<span class="z-pill z-prep">⚡点火≥${z.trigger_price.toFixed(2)}</span> <span style="color:#b91c1c;font-weight:700;font-size:11px;">破${z.box_floor.toFixed(2)}删</span>`
        : `<span class="z-pill z-buy">吸${z.dip_px.toFixed(2)}</span> <span style="color:#b91c1c;font-weight:700;font-size:11px;">损${z.stop_line.toFixed(2)}</span> <span style="color:#9a3412;font-weight:700;font-size:11px;">卖7半:${(z.split30_px || z.sell_lo).toFixed(2)}/卖10锁:${z.sell_hi.toFixed(2)}</span>`);
    const v17Row = r._v17 || classifyV17Stock(r);
    const rmbCls = isRowHold(r) ? (r._hold && r._hold.pnl >= 0 ? "good" : "bad") : (v17Row.canTrade ? "good" : (v17Row.pausedByMarket ? "warn" : (v17Row.tier === "POISON" ? "bad" : "warn")));
    const rmbLine = isRowHold(r) && r._hold
      ? `📅 <b>第${calcHoldTradeDaysJs(r)}/5天</b> ｜ 守损 <b>${(Number(r.hold_cost)*0.955).toFixed(2)}</b> ｜ ${isV17Sell7() ? `冲${(Number(r.hold_cost)*1.03).toFixed(2)}卖半/+7%或T+5清` : `冲+6%锁${(Number(r.hold_cost)*1.05).toFixed(2)}/T+5清`}`
      : (v17Row.stockQualified
        ? `${v17Row.pausedByMarket ? "⏳暂锁·原计划" : "💰建议"}买 <b>${fmtRmbShort(v17Row.budgetRmb)}</b>(${v17Row.shares}股) ｜ 挣<b class="up">${fmtRmbShort(v17Row.winLoRmb,true)}</b> 损<b class="down">${fmtRmbShort(v17Row.stopLossRmb,true)}</b> ｜ 期望<b>${fmtRmbShort(v17Row.expRmb,true)}</b>(${v17Row.histWin}%)`
        : `📊 试算${fmtRmbShort(v17Row.budgetRmb)}：损<b class="down">${fmtRmbShort(v17Row.stopLossRmb,true)}</b> ｜ 期望<b>${fmtRmbShort(v17Row.expRmb,true)}</b>(${v17Row.histWin}%·${v17Row.tier === "POISON" ? "硬伤禁买" : "非双核不买"})`);
    const uRow = getUnifiedStockVerdictJs(r);
    const failChipsRow = (!isRowHold(r) && uRow.failChipsHtml) ? `<div class="fail-reasons-row">${uRow.failChipsHtml}</div>` : "";
    const actionZoneCell = `<div>${liveZonePill}</div>${failChipsRow}<div class="zone-sub-sig">${esc(shortSig)}</div><div>${priceGuide}</div><div class="rmb-row ${rmbCls}">${rmbLine}</div>`;

    // 第 4 列：老王明暗盘 + 明暗总和（放在实时裁决后面）
    let lwCell = "";
    if (pt === "COIL_PREP") {
      lwCell = `<div class="lw-stack" style="color:#64748b;text-align:center;">🔭 预备观察<br><span style="font-size:10.5px;">免验老王</span></div>`;
    } else {
      const lwPart = parseTsParts(r.lw_ts);
      const mpRawShow = hasAnyLwValueJs(r) ? r.lw_mingpan : (isT1DipWatchRow(r) ? r.signal_lw_mp : null);
      const apRawShow = hasAnyLwValueJs(r) ? r.lw_anpan : (isT1DipWatchRow(r) ? r.signal_lw_ap : null);
      const mpW = parseToWan(mpRawShow), apW = parseToWan(apRawShow);
      const hasLwVal = !isNaN(mpW) || !isNaN(apW);
      const totLwW = hasLwVal ? ((isNaN(mpW) ? 0 : mpW) + (isNaN(apW) ? 0 : apW)) : null;
      const isShowingYest = !hasAnyLwValueJs(r) && isT1DipWatchRow(r) && hasLwVal;
      let lwAgeHtml = `<span class="lw-age warn" onclick="goFetchLaowang(['${esc(codeStr)}'])">⚡ 单票验资</span>`;
      if (isShowingYest) {
        lwAgeHtml = `<span class="lw-age ok" onclick="goFetchLaowang(['${esc(codeStr)}'])">🔒 昨验通过(可复查)</span>`;
      } else if (hasLwVal) {
        if (r._lwExp) lwAgeHtml = `<span class="lw-age exp" onclick="goFetchLaowang(['${esc(codeStr)}'])">⏳ 过期·复验</span>`;
        else if (r._lwWarn) lwAgeHtml = `<span class="lw-age warn" onclick="goFetchLaowang(['${esc(codeStr)}'])">⏳ ${r._lwAge}分·复验</span>`;
        else lwAgeHtml = `<span class="lw-age ok" onclick="goFetchLaowang(['${esc(codeStr)}'])">✓ ${lwPart ? lwPart.hmStr : "新鲜"}</span>`;
      }
      lwCell = `<div class="lw-stack">${isShowingYest ? "昨明" : "明"} ${fmtWanOrYi(mpRawShow)}<br>${isShowingYest ? "昨暗" : "暗"} ${fmtWanOrYi(apRawShow)}<div class="lw-sum-row">合 ${totLwW !== null ? fmtWanOrYi(totLwW) : '<span style="color:#94a3b8;">-</span>'}</div>${lwAgeHtml}</div>`;
    }

    return `<tr class="${rowCls}" data-code="${esc(codeStr)}">
      <td>
        <div class="stk-cell">
          <input type="checkbox" class="stk-chk row-chk" ${SELECTED_CODES.has(codeStr) ? "checked" : ""} onchange="toggleRowSelect('${esc(codeStr)}', this.checked)">
          <div class="stk-link" onclick="openBriefModal('${esc(codeStr)}')">
            <div class="stk-row1"><span class="stk-sc ${scCls}">${scDisp}</span><span class="name">${esc(r.name)}</span></div>
            <div class="stk-row2">${esc(codeStr)} · ${esc(indLabel)}</div>
            ${subHtml ? `<div class="stk-row3">${subHtml}</div>` : ""}
          </div>
        </div>
      </td>
      <td>${sigPriceCell}</td>
      <td style="text-align:left;">${actionZoneCell}</td>
      <td>${lwCell}</td>
      <td>
        <div class="act-grid">
          <button class="btn-mini btn-brief" onclick="openBriefModal('${esc(codeStr)}')">诊断</button>
          ${isRowSmart(r) ? `<button class="btn-mini btn-to-watch" onclick="promoteToManual('${esc(codeStr)}')">+自选</button>` : `<button class="btn-mini btn-chart" onclick="openFourCharts('${esc(codeStr)}')">四图</button>`}
          <button class="${isRowHold(r) ? 'btn-mini btn-hold has-pos' : 'btn-mini btn-hold'}" onclick="openHoldModal('${esc(codeStr)}')">持仓</button>
          <button class="btn-mini btn-del" onclick="openSingleDeleteModal('${esc(codeStr)}','${esc(r.name)}')">删</button>
        </div>
      </td>
    </tr>`;
  });
  const emptyMap = {
    hold: "尚未录入持仓股（买进后点行尾「持仓」填成本，开启纯成本防守与钉钉提醒）",
    t1_buy: "今天暂无昨天验过的 T+1 可买票（请看「📋 今日新选 T0」选股并验老王，明早自动进入这里）",
    t0_new: "当前暂无今日新选精品（点顶部「🎯 选股」全主板扫描，仅保留换手≥1.2%且≥75分精品）",
    manual_smart: "当前诊股/自选为空（点顶部「🩺 诊股」输入代码/名称或截图识股）",
    drawer: "当前预备池与过期/淘汰抽屉干干净净！",
  };
  document.getElementById("tbody").innerHTML = htmlList.length ? htmlList.join("") : `<tr><td colspan="5" style="padding:24px;color:#64748b;">${emptyMap[VIEW_TAB] || "当前列表为空"}</td></tr>`;
  const setCnt = (id, v) => { const e = document.getElementById(id); if (e) e.textContent = v; };
  setCnt("tCntHold", holdCnt);
  setCnt("tCntT1", t1Cnt);
  setCnt("tCntT0", t0Cnt);
  setCnt("tCntSmart", smartManualCnt);
  setCnt("tCntDrawer", drawerCnt);
  setCnt("drCntNeedLw", allRows.filter(isRowNeedLwInDrawer).length);
  setCnt("drCntFail", allRows.filter(isRowFailedInDrawer).length);
  setCnt("drCntPrep", allRows.filter(r => isRowDrawer(r) && normalizePoolTypeJs(r.pool_type) === "COIL_PREP").length);
  const phaseLabelMap = { CALL_AUCTION: "9:25集合竞价", EARLY_BAN: "早盘防追高", INTRADAY: "盘中盯-1.5%绿区", TAIL_CONFIRM: "尾盘确认", AFTER_HOURS: "盘后复盘定格" };
  const shSt = getLiveShBull20();
  const ma20Flag = shSt.ma20 > 0 ? (shSt.bull20 ? `20线(${shSt.ma20.toFixed(0)})上` : `⚠️破20线(${shSt.ma20.toFixed(0)})`) : "";
  const staleTag = (LIVE_QUOTE_DATE && STATE.tech_date && LIVE_QUOTE_DATE > STATE.tech_date) ? ` ⚠️图旧(${STATE.tech_date})` : "";
  const shDisp = LIVE_MKT.shClose != null ? `${LIVE_MKT.shClose.toFixed(2)} (${LIVE_MKT.shPct >= 0 ? "+" : ""}${LIVE_MKT.shPct.toFixed(2)}%)` : `${STATE.sh_close || "--"} (${STATE.sh_pct || "--"}%)`;
  document.getElementById("metaLine").textContent = `上证 ${shDisp} ${ma20Flag} ｜ ${phaseLabelMap[STATE.time_phase] || "盘后定格"}${staleTag} ｜ ${STATE.lw_status || "待抓老王"}`;
  const hmSumEl = document.getElementById("homeMarketSummaryTxt");
  if (hmSumEl) {
    const mbS = STATE.market_breadth || {};
    const shS = getLiveShBull20();
    const hubS = getActiveHub();
    const ma3S = mbS.ma3_up_ratio != null ? ` · 3日均${Number(mbS.ma3_up_ratio).toFixed(0)}%` : "";
    const brS = mbS.total ? `涨${mbS.up_ratio}%${ma3S}` : "广度待扫";
    const hS = hubS && evaluateHubMacroState(hubS).ready ? evaluateHubMacroState(hubS).title.replace(/^[^\s]+\s*/, "").slice(0, 18) : "老王中枢待同步";
    const scisSum = getMarketScissorState();
    const scisLbl = scisSum.active ? " · ⚠️剪刀差半仓" : "";
    hmSumEl.textContent = `🧭 ${shS.bull20 ? "20线上" : "破20线"}${scisLbl} · ${brS} ｜ ${hS}（点此展开）`;
  }
  renderFreshnessBar(); renderBreadthBar(); renderHubBar(); renderAuctionBar(); updateFilterHighlights(); updateSelectUI(); updateHighWinModeBtn();
}
function parseQtIndexPct(sym) {
  const raw = window["v_" + sym]; if (!raw) return null;
  const p = raw.split("~"); if (p.length < 35) return null;
  const price = parseFloat(p[3]), prev = parseFloat(p[4]);
  return (price > 0 && prev > 0) ? { close: price, pct: (price - prev) / prev * 100 } : null;
}
function isAnyInputModalOpen() {
  return ["addModal", "holdModal", "importModal", "patModal", "screenModal", "deleteModal"].some(id => {
    const el = document.getElementById(id);
    return Boolean(el && el.classList.contains("show"));
  });
}
function refreshLiveQuotes(manual) {
  if (!manual && (INPUT_LOCK || isAnyInputModalOpen())) { PENDING_TABLE_RENDER = true; return; }
  const rows = STATE.rows || [];
  const syms = ["sh000001", "sz399006", "sh000852"].concat(rows.map(r => getPrefix(r.code) + r.code));
  const old = document.getElementById("qqQuoteScript"); if (old) old.remove();
  const sc = document.createElement("script");
  sc.id = "qqQuoteScript"; sc.charset = "gbk";
  sc.src = "https://qt.gtimg.cn/q=" + syms.join(",") + "&_=" + Date.now();
  sc.onload = () => {
    if (!manual && (INPUT_LOCK || isAnyInputModalOpen())) { PENDING_TABLE_RENDER = true; return; }
    const shObj = parseQtIndexPct("sh000001"), cybObj = parseQtIndexPct("sz399006"), z1000Obj = parseQtIndexPct("sh000852");
    if (shObj) { LIVE_MKT.shClose = shObj.close; LIVE_MKT.shPct = shObj.pct; }
    if (cybObj) LIVE_MKT.cybPct = cybObj.pct;
    if (z1000Obj) LIVE_MKT.zz1000Pct = z1000Obj.pct;
    let updated = 0, detectedDate = "";
    const shParts = (window["v_sh000001"] || "").split("~");
    if (shParts.length > 30 && /^\d{8}/.test(shParts[30])) detectedDate = `${shParts[30].slice(0, 4)}-${shParts[30].slice(4, 6)}-${shParts[30].slice(6, 8)}`;
    rows.forEach(r => {
      const p = (window["v_" + getPrefix(String(r.code).trim()) + String(r.code).trim()] || "").split("~");
      if (p.length >= 40 && /^\d{8}/.test(String(p[30] || ""))) {
        const dStr = `${p[30].slice(0, 4)}-${p[30].slice(4, 6)}-${p[30].slice(6, 8)}`;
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
          if (todayCache[c]) { r.lw_mingpan = todayCache[c].mp; r.lw_anpan = todayCache[c].ap; r.lw_ts = todayCache[c].ts || ""; keptToday++; }
          else { r.lw_mingpan = null; r.lw_anpan = null; r.lw_ts = ""; }
        });
        STATE.lw_status = keptToday > 0 ? `老王 ${keptToday}/${rows.length}` : "新交易日·待抓老王";
        if (STATE.lw_hub && STATE.lw_hub.d && STATE.lw_hub.d < detectedDate) STATE.lw_hub = null;
      }
    }
    const holdCache = getHoldCache();
    let holdPeakUpdated = false;
    rows.forEach(r => {
      const codeStr = String(r.code).trim(), raw = window["v_" + getPrefix(codeStr) + codeStr];
      if (!raw) return;
      const p = raw.split("~"); if (p.length < 40) return;
      const price = parseFloat(p[3]), prev = parseFloat(p[4]), openP = parseFloat(p[5]), vol = parseFloat(p[6]);
      const highP = parseFloat(p[33]), lowP = parseFloat(p[34]), amtWan = parseFloat(p[37]), hsl = parseFloat(p[38]);
      const ztP = p.length > 47 ? parseFloat(p[47]) : 0, ts = String(p[30] || "");
      const mmdd = ts.length >= 8 ? (ts.slice(4, 6) + "-" + ts.slice(6, 8)) : "";
      if (price > 0) {
        r.price = price;
        if (!isNaN(prev) && prev > 0) r.prev_close = prev;
        if (!isNaN(openP) && openP > 0) r.day_open = openP;
        if (!isNaN(highP) && highP > 0) r.day_high = highP;
        if (!isNaN(lowP) && lowP > 0) r.day_low = lowP;
        if (prev > 0) r.change_pct = (price - prev) / prev * 100;
        if (ztP > 0 && price >= ztP - 0.005 && Math.abs(price - highP) < 0.005) r.is_zt = true;
        else if (ztP > 0) r.is_zt = false;
        if (!isNaN(hsl)) r.hsl = hsl;
        if (!isNaN(amtWan) && amtWan > 0) {
          r.raw_amt_wan = amtWan; r.amt_wan = amtWan;
          if (!isNaN(vol) && vol > 0) {
            const liveVwap = (amtWan * 10000.0) / (vol * 100.0);
            if (liveVwap >= lowP * 0.99 && liveVwap <= highP * 1.01) { r.live_vwap = Math.round(liveVwap * 100) / 100; r.vwap_hold = (price >= liveVwap); }
          }
        }
        if (p[1]) r.name = p[1];
        if (Number(r.hold_cost || 0) > 0) {
          const boughtEarlier = Boolean(r.hold_date && detectedDate && r.hold_date < detectedDate);
          const candPeak = boughtEarlier && highP > 0 ? Math.max(price, highP) : price;
          if (candPeak > Number(r.hold_peak || r.hold_cost)) {
            r.hold_peak = Math.round(candPeak * 1000) / 1000;
            if (holdCache[codeStr] && !holdCache[codeStr].cleared) { holdCache[codeStr].peak = r.hold_peak; holdPeakUpdated = true; }
          }
        }
        const ch = CHARTS_MAP[codeStr];
        if (ch && Array.isArray(ch.dates) && Array.isArray(ch.ohlc) && ch.dates.length) {
          const lastIdx = ch.dates.length - 1;
          if (mmdd && ch.dates[lastIdx] === mmdd && openP > 0 && highP > 0 && lowP > 0) ch.ohlc[lastIdx] = [openP, price, lowP, highP];
        }
        updated++;
      }
    });
    if (holdPeakUpdated) saveHoldCache(holdCache);
    LAST_LIVE_MS = Date.now(); LAST_LIVE_TIME = getBjPartsNow().timeStr;
    recomputeAndSortAll();
    if (manual || !isAnyInputModalOpen()) { renderTable(); updateOpenModalLiveDom(); } else { PENDING_TABLE_RENDER = true; }
    if (manual) showStatus(`✅ 实时行情、20线总闸与中枢已强刷（${updated}只 · ${LAST_LIVE_TIME}）`, false);
  };
  sc.onerror = () => { if (manual) showStatus("⚠️ 实时行情拉取超时，请稍后再试。", "err"); };
  document.body.appendChild(sc);
}
function toggleAutoLive() {
  AUTO_LIVE = !AUTO_LIVE;
  const pill = document.getElementById("livePill");
  if (AUTO_LIVE) { pill.textContent = "🟢 现价15秒自动刷新"; pill.style.background = "#ecfdf5"; pill.style.color = "#059669"; refreshLiveQuotes(false); startLiveLoop(); }
  else { pill.textContent = "⏸ 自动刷新已暂停"; pill.style.background = "#f1f5f9"; pill.style.color = "#64748b"; if (LIVE_TIMER) clearInterval(LIVE_TIMER); renderFreshnessBar(); }
}
function startLiveLoop() {
  if (LIVE_TIMER) clearInterval(LIVE_TIMER);
  LIVE_TIMER = setInterval(() => {
    LIVE_LOOP_TICKS++;
    if (AUTO_LIVE && !document.hidden && !isAnyInputModalOpen()) {
      refreshLiveQuotes(false);
      if (LIVE_LOOP_TICKS % 12 === 0) fetchLiveNewsRadar(false);
    } else if (!isAnyInputModalOpen()) renderFreshnessBar();
  }, 15000);
}
async function syncLatestDataFromGh() {
  if (!getPat() || !REPO) return;
  const keepCode = OPEN_CHART_CODE || PROTECT_MODAL_CODE || "";
  try {
    const { data } = await ghGetJsonFile("docs/data.json");
    if (data && Array.isArray(data.rows)) {
      STATE = data;
      if (!STATE.tech_date) STATE.tech_date = STATE.trade_date || "";
      if (!STATE.lw_date) STATE.lw_date = STATE.trade_date || "";
      STALE_WARNED = false;
      mergeCachedLaowangIntoState();
      ensureSmartRowsAndNavSurvive(keepCode);
      if (!isAnyInputModalOpen()) {
        renderTable();
        if (keepCode) {
          OPEN_CHART_CODE = keepCode;
          openStockModal(keepCode, MODAL_TAB || "brief");
        } else {
          updateOpenModalLiveDom();
        }
        refreshLiveQuotes(false);
      } else {
        PENDING_TABLE_RENDER = true;
      }
      fetchIndustriesForPool(); fetchAnnouncementsForPool(); autoHealPendingLocalCalc();
    }
    CHARTS_LOADED = false; ensureChartsLoaded(true);
  } catch (e) { console.log("同步data.json跳过:", e.message); }
}
function refreshSingleQuote(code) {
  const cStr = String(code || "").trim();
  if (!cStr) return;
  const r = (STATE.rows || []).find(x => String(x.code).trim() === cStr);
  const sym = getPrefix(cStr) + cStr;
  const sc = document.createElement("script");
  sc.charset = "gbk";
  sc.src = `https://qt.gtimg.cn/q=${sym}&_=${Date.now()}`;
  showGlobalRefresh(`⚡ 正在单票秒刷 ${r ? r.name : cStr}(${cStr}) 实时现价...`, "fast", 0, false);
  sc.onload = () => {
    try { sc.remove(); } catch (_) {}
    const raw = window["v_" + sym];
    if (raw && r) {
      const p = raw.split("~");
      if (p.length >= 40) {
        const price = parseFloat(p[3]), prev = parseFloat(p[4]), openP = parseFloat(p[5]), vol = parseFloat(p[6]);
        const highP = parseFloat(p[33]), lowP = parseFloat(p[34]), amtWan = parseFloat(p[37]), hsl = parseFloat(p[38]);
        if (price > 0) {
          r.price = price;
          if (!isNaN(openP) && openP > 0) r.day_open = openP;
          if (!isNaN(highP) && highP > 0) r.day_high = highP;
          if (!isNaN(lowP) && lowP > 0) r.day_low = lowP;
          if (prev > 0) r.change_pct = (price - prev) / prev * 100;
          if (!isNaN(hsl)) r.hsl = hsl;
          if (!isNaN(amtWan) && amtWan > 0) {
            r.raw_amt_wan = amtWan; r.amt_wan = amtWan;
            if (!isNaN(vol) && vol > 0) {
              const liveVwap = (amtWan * 10000.0) / (vol * 100.0);
              if (liveVwap >= lowP * 0.99 && liveVwap <= highP * 1.01) { r.live_vwap = Math.round(liveVwap * 100) / 100; r.vwap_hold = (price >= liveVwap); }
            }
          }
        }
      }
    }
    LAST_LIVE_MS = Date.now(); LAST_LIVE_TIME = getBjPartsNow().timeStr;
    recomputeAndSortAll();
    renderTable();
    updateOpenModalLiveDom();
    showGlobalRefresh(`✅ 单票现价已秒刷：${r ? r.name : cStr} <b>${r ? Number(r.price||0).toFixed(2) : "-"}</b>（${LAST_LIVE_TIME}）`, "done", 3500, false);
  };
  sc.onerror = () => { try { sc.remove(); } catch (_) {} showGlobalRefresh("⚠️ 单票现价刷新超时，请稍后再试", "err", 4000, false); };
  document.body.appendChild(sc);
}

async function writeDiagReqFile(codes) {
  const cleanCodes = Array.from(new Set((codes || []).map(c => String(c).trim()).filter(Boolean)));
  await ghUpdateJsonWithRetry("diag_req.json", () => ({ codes: cleanCodes, ts: getBjPartsNow().fullStr }), `单票热插拔重算请求 ${cleanCodes.join(",")}`, {});
}

async function triggerFullPoolRecalc() {
  if (!requirePat()) return false;
  // 清空单票请求，确保走全池统一刷新
  try { await writeDiagReqFile([]); } catch (_) {}
  return await triggerCloudWatch("watch_only", "正在全池统一重算所有股票四图与信号（完成后自动刷新界面）...", {}, false);
}

function ensureSmartRowsAndNavSurvive(targetCode="") {
  const saved = loadSmartBatchState();
  const navCodes = Array.from(new Set(
    (Array.isArray(MODAL_NAV_CODES) && MODAL_NAV_CODES.length ? MODAL_NAV_CODES : [])
      .concat(saved && saved.codes ? saved.codes : [])
      .concat((STATE.rows || []).filter(isRowSmart).map(x => String(x.code).trim()))
      .concat(targetCode ? [String(targetCode).trim()] : [])
      .filter(Boolean)
  ));
  const today = getEffectiveTradeDate() || getBjPartsNow().dateStr;
  STATE.rows = STATE.rows || [];
  const byCode = {};
  STATE.rows.forEach(r => { byCode[String(r.code).trim()] = r; });
  navCodes.forEach(c => {
    if (byCode[c]) {
      if (saved && saved.codes && saved.codes.includes(c) && !isRowManualOnly(byCode[c])) {
        byCode[c].source = "smart";
        byCode[c].group = "一键智选";
      }
      if (Number(byCode[c].focus_score || 0) > 0 || CHARTS_MAP[c]) {
        byCode[c].need_calc = false;
      }
    } else {
      STATE.rows.unshift({
        code: c, name: c, group: "一键智选", source: "smart",
        added_date: today, tech_date: STATE.tech_date || today,
        pool_type: "DIAG", matched_engines: [], v98_tag: "一键智选·待点计算",
        hit_summary: "⏳ 待点计算", real_industry: "",
        price: 0, change_pct: 0, hsl: 0, focus_score: 0, rank_score: 0, lights: 0, need_calc: true,
        zones: { dip_px: 0, stop_line: 0, buy_lo: 0, buy_hi: 0, sell_lo: 0, sell_hi: 0 },
      });
    }
  });
  if (navCodes.length > 0) {
    MODAL_NAV_CODES = navCodes;
    MODAL_NAV_TITLE = "🩺 一键智选";
    saveSmartBatchState(MODAL_NAV_CODES, MODAL_NAV_TITLE);
  }
  recomputeAndSortAll();
}

async function triggerBatchModalRecalc() {
  if (!requirePat()) return false;
  const saved = loadSmartBatchState();
  const codes = Array.from(new Set(
    (Array.isArray(MODAL_NAV_CODES) && MODAL_NAV_CODES.length ? MODAL_NAV_CODES : [])
      .concat(saved && saved.codes ? saved.codes : [])
      .map(c => String(c).trim()).filter(Boolean)
  ));
  if (!codes.length) {
    if (OPEN_CHART_CODE) return await triggerSingleStockRecalc(OPEN_CHART_CODE, "");
    return false;
  }
  const curOpen = OPEN_CHART_CODE || codes[0];
  PROTECT_MODAL_CODE = curOpen;
  saveReturnModalCode(curOpen);
  showGlobalRefresh(`☁️ 正在同步并刷新本批 ${codes.length} 只后台四图与评分（保持弹窗不关）...`, "fast", 0, false);
  try {
    const today = getBjPartsNow().dateStr;
    const rowsByCode = {};
    (STATE.rows || []).forEach(r => { rowsByCode[String(r.code).trim()] = r; });
    await ghUpdateJsonWithRetry("stock_pool.json", pool => {
      const list = Array.isArray(pool) ? pool : [], byCode = {};
      list.forEach(x => { byCode[String(x.code).trim()] = x; });
      codes.forEach(c => {
        if (!byCode[c]) {
          const r = rowsByCode[c];
          list.unshift({ code: c, name: (r && r.name) || c, group: (r && r.group) || "一键智选", source: (r && r.source) || "smart", added_date: today });
          byCode[c] = list[0];
        } else if (byCode[c].source !== "manual") {
          byCode[c].source = "smart";
          byCode[c].group = "一键智选";
        }
      });
      return list;
    }, `一键智选同步批次 ${codes.length} 只`, []);
    await writeDiagReqFile(codes);
  } catch (e) {
    showGlobalRefresh(`❌ 写入后台刷新请求失败：${esc(explainGhError(e))}`, "err", 6000, false);
    return false;
  }
  const ok = await triggerCloudWatch("watch_only", `正在后台极速计算本批 ${codes.length} 只四联图与评分...`, {}, true);
  ensureSmartRowsAndNavSurvive(curOpen);
  renderTable();
  if (ok) {
    await ensureChartsLoaded(true, curOpen);
    openStockModal(curOpen, "brief");
  } else if (curOpen) {
    openStockModal(curOpen, "brief");
  }
  return ok;
}

async function triggerSingleStockRecalc(code, name) {
  if (!requirePat()) return false;
  const cStr = String(code || "").trim();
  const label = name ? `${name}(${cStr})` : cStr;
  PROTECT_MODAL_CODE = cStr;
  saveReturnModalCode(cStr);
  showGlobalRefresh(`⚡ 正在提交【仅重算 ${label}】单票快算请求（保持弹窗不关）...`, "fast", 0, false);
  try {
    await writeDiagReqFile([cStr]);
  } catch (e) {
    showGlobalRefresh(`❌ 写入单票请求失败：${esc(explainGhError(e))}`, "err", 6000, false);
    return false;
  }
  const ok = await triggerCloudWatch("watch_only", `正在单票极速重算 ${label}（只算此股不动全池）...`, {}, true);
  ensureSmartRowsAndNavSurvive(cStr);
  renderTable();
  if (ok) {
    await ensureChartsLoaded(true, cStr);
    openStockModal(cStr, MODAL_TAB);
  } else if (cStr) {
    openStockModal(cStr, MODAL_TAB);
  }
  return ok;
}

async function triggerCloudWatch(runMode, tipMsg, extraInputs={}, isFastSingle=false) {
  if (!requirePat()) return false;
  const b1 = document.getElementById("btnRefreshFund"), b2 = document.getElementById("btnScreen");
  const origB1 = b1 ? b1.textContent : "", origB2 = b2 ? b2.textContent : "";
  if (b1) { b1.disabled = true; if (runMode === "watch_only" && !isFastSingle) b1.textContent = "⏳ 全池重算中..."; }
  if (b2) { b2.disabled = true; if (runMode === "screen_and_watch") b2.textContent = "⏳ 选股扫描中..."; }
  CLOUD_RUNNING_MODE = runMode; CLOUD_START_MS = Date.now(); renderFreshnessBar();
  const barMode = isFastSingle ? "fast" : "busy";
  showStatus("🚀 " + tipMsg, false);
  showGlobalRefresh(`⏳ ${esc(tipMsg)}（完成后自动刷新界面）`, barMode, 0, false);
  try {
    const startTs = Date.now(), wf = await resolveWorkflowInfo(), wfId = wf.id;
    const baseInputs = Object.assign({ run_mode: runMode }, extraInputs);
    try {
      await ghReq(`actions/workflows/${wfId}/dispatches`, "POST", { ref: "main", inputs: baseInputs });
    } catch (e) {
      if (e.status === 422) {
        const legacyInputs = {
          run_mode: runMode,
          use_box: extraInputs.use_box || "true",
          use_gap: "false",
          use_dragon: extraInputs.use_dragon || "true",
          use_keyword: extraInputs.use_keyword || "true",
          use_prep: extraInputs.use_prep || "true",
          clear_old_auto: extraInputs.clear_old_auto || "true",
        };
        try { await ghReq(`actions/workflows/${wfId}/dispatches`, "POST", { ref: "main", inputs: runMode === "screen_and_watch" ? legacyInputs : { run_mode: runMode } }); }
        catch (e2) { if (e2.status === 422) await ghReq(`actions/workflows/${wfId}/dispatches`, "POST", { ref: "main" }); else throw e2; }
      } else throw e;
    }
    let done = false, isSuccess = false;
    for (let i = 0; i < 120; i++) {
      await new Promise(r => setTimeout(r, 2000));
      renderFreshnessBar();
      const sec = Math.round((Date.now() - startTs) / 1000);
      const runs = await ghReq(`actions/workflows/${wfId}/runs?per_page=1`);
      const run = (runs.workflow_runs || [])[0];
      if (!run || new Date(run.created_at).getTime() < startTs - 15000) {
        showGlobalRefresh(`⏳ ${esc(tipMsg)}（云端排队中 ${sec} 秒 · 完成后自动刷新）`, barMode, 0, false);
        continue;
      }
      if (run.status === "completed") {
        done = true;
        if (run.conclusion === "success") {
          if (!isFastSingle) USER_CHOSE_TAB = false;
          CLOUD_RUNNING_MODE = "";
          showGlobalRefresh(`🔄 云端计算完成（${sec}秒），正在自动拉取最新数据并刷新界面...`, "done", 0, false);
          await Promise.all([syncLatestDataFromGh(), ensureChartsLoaded(true)]);
          renderTable();
          updateOpenModalLiveDom();
          const doneTime = getBjPartsNow().timeStr;
          const jobName = isFastSingle ? "单票极速诊断" : (runMode === "screen_and_watch" ? "V15.6全主板王牌选股" : (runMode === "ocr_and_watch" ? "截图识股诊断" : "全池云端重算"));
          const doneTxt = `✅ 【${jobName}】已完成（${doneTime} · 耗时 ${sec} 秒），界面已自动刷新为最新数据！`;
          showStatus(doneTxt, false);
          showGlobalRefresh(doneTxt, "done", 10000, true);
          try { if (navigator.vibrate) navigator.vibrate(80); } catch (_) {}
          isSuccess = true;
        } else {
          const errTxt = `⚠️ 云端任务失败（${run.conclusion}），请查看 GitHub Actions 日志。`;
          showStatus(errTxt, "err");
          showGlobalRefresh(errTxt, "err", 0, false);
        }
        break;
      } else {
        const stCn = run.status === "queued" ? "排队中" : (run.status === "in_progress" ? "计算中" : run.status);
        showStatus(`⏳ ${tipMsg}（已用 ${sec} 秒，状态：${stCn}｜完成后自动刷新页面）`, false);
        showGlobalRefresh(`⏳ ${esc(tipMsg)}（已用 ${sec} 秒 · ${stCn} · 完成后自动刷新）`, barMode, 0, false);
      }
    }
    if (!done) {
      const waitTxt = "⏳ 云端仍在运行，稍后点「🔄 刷新四图(免遥控)」即可看到最新结果。";
      showStatus(waitTxt, "warn");
      showGlobalRefresh(waitTxt, "err", 8000, true);
    }
    return isSuccess;
  } catch (e) {
    const failTxt = "❌ 遥控触发失败：" + esc(explainGhError(e));
    showStatus(failTxt, "err");
    showGlobalRefresh(failTxt, "err", 0, false);
    return false;
  } finally {
    CLOUD_RUNNING_MODE = ""; renderFreshnessBar();
    if (b1) { b1.disabled = false; b1.textContent = origB1 || "☁️ 全池重算"; }
    if (b2) { b2.disabled = false; b2.textContent = origB2 || "🎯 V15.7王牌选股"; }
  }
}
function openScreenModal() { if (requirePat()) openModal("screenModal"); }
async function submitRunScreener() {
  const ctx = getLiveTimeContext();
  if (ctx.timePhase === "CALL_AUCTION") { closeModal("screenModal"); return showStatus("🔔 当前为 9:25-9:29 集合竞价期，请等 9:30 开盘走稳（建议 9:35 后）再点选股。", "warn"); }
  const useBox = document.getElementById("chkEngBox").checked;
  const useDragon = document.getElementById("chkEngDragon").checked;
  const useKw = document.getElementById("chkEngKw").checked;
  const usePrep = document.getElementById("chkEngPrep").checked;
  if (!useBox && !useDragon && !useKw && !usePrep) return alert("请至少勾选 1 套引擎或预备池");
  const inputs = {
    use_box: useBox ? "true" : "false",
    use_gap: "false",
    use_dragon: useDragon ? "true" : "false",
    use_keyword: useKw ? "true" : "false",
    use_prep: usePrep ? "true" : "false",
    pick_3_active: document.getElementById("chk3Act").checked ? "true" : "false",
    pick_2_active: document.getElementById("chk2Act").checked ? "true" : "false",
    clear_old_auto: document.getElementById("chkClearOldAuto").checked ? "true" : "false",
  };
  closeModal("screenModal");
  try { await writeDiagReqFile([]); } catch (_) {}
  await triggerCloudWatch("screen_and_watch", "正在运行 V15.7 全主板王牌选股 + 统一刷新全池（约 70 秒）...", inputs, false);
}
function resolveNameByQt(code) {
  return new Promise(resolve => {
    const sym = getPrefix(code) + code, sc = document.createElement("script");
    sc.charset = "gbk"; sc.src = "https://qt.gtimg.cn/q=" + sym + "&_=" + Date.now();
    let done = false;
    const finish = (nm) => { if (done) return; done = true; clearTimeout(timer); try { sc.remove(); } catch (_) {} resolve(nm || ""); };
    const timer = setTimeout(() => finish(""), 3500);
    sc.onload = () => { const p = (window["v_" + sym] || "").split("~"); finish((p.length > 2 && p[1]) ? p[1].trim() : ""); };
    sc.onerror = () => finish("");
    document.body.appendChild(sc);
  });
}
function resolveByEastmoneySuggest(kw) {
  return new Promise(resolve => {
    const cb = `_dwlEmSug_${Math.floor(Math.random() * 1000000)}`;
    const sc = document.createElement("script");
    let done = false;
    const finish = (val) => {
      if (done) return; done = true; clearTimeout(timer);
      try { delete window[cb]; } catch (_) { window[cb] = undefined; }
      try { sc.remove(); } catch (_) {}
      resolve(val);
    };
    const timer = setTimeout(() => finish(null), 3800);
    window[cb] = (res) => {
      try {
        const list = (res && res.QuotationCodeTable && Array.isArray(res.QuotationCodeTable.Data)) ? res.QuotationCodeTable.Data : [];
        const aList = list.filter(x => x && /^\d{6}$/.test(String(x.Code || "")) && (x.MktNum === "0" || x.MktNum === "1") && /A|Stock/i.test(String(x.SecurityTypeName || x.Classify || "A")));
        const mbList = aList.filter(x => /^(60|00)\d{4}$/.test(String(x.Code)));
        const exactMb = mbList.find(x => x.Code === kw || x.Name === kw) || mbList[0];
        if (exactMb) return finish({ ok: true, code: String(exactMb.Code), name: String(exactMb.Name || exactMb.Code) });
        const nonMb = aList.find(x => x.Code === kw || x.Name === kw) || aList[0];
        if (nonMb) return finish({ ok: false, reason: `${nonMb.Name}(${nonMb.Code})非沪深主板(60/00)` });
      } catch (_) {}
      finish(null);
    };
    sc.onerror = () => finish(null);
    sc.src = `https://searchapi.eastmoney.com/api/suggest/get?input=${encodeURIComponent(kw)}&type=14&token=D43BF722C8E33BDC906FB84D85E326E8&count=8&cb=${cb}&_=${Date.now()}`;
    document.head.appendChild(sc);
  });
}
async function resolveStockBySmartbox(rawToken) {
  const kw = String(rawToken || "").trim().replace(/^[\d一二三四五六七八九十]+[\.、\)）]/, "").replace(/^(sh|sz|SH|SZ)/, "").trim();
  if (!kw) return null;
  // 1) 若直接输入 6 位代码：直查腾讯行情（100%精准不误配指数/ETF），非主板明确报原因
  if (/^\d{6}$/.test(kw)) {
    if (/^(60|00)\d{4}$/.test(kw)) {
      const nm = await resolveNameByQt(kw);
      if (nm) return { ok: true, code: kw, name: nm };
      return { ok: false, reason: `未查到主板代码 ${kw}` };
    }
    const nmOther = await resolveNameByQt(kw);
    const boardTxt = kw.startsWith("30") ? "创业板" : (kw.startsWith("688") ? "科创板" : "非主板");
    return { ok: false, reason: `${nmOther || kw}(${kw})属${boardTxt}，本系统仅做沪深主板(60/00)` };
  }
  // 2) 中文名称/拼音：先查腾讯 Smartbox（严格过滤只选 GP-A 且优先沪深主板 60/00）
  const qqRes = await new Promise(resolve => {
    const old = document.getElementById("qqSmartScript"); if (old) old.remove();
    window.v_hint = "";
    const sc = document.createElement("script");
    sc.id = "qqSmartScript";
    sc.src = "https://smartbox.gtimg.cn/s3/?v=2&q=" + encodeURIComponent(kw) + "&t=gp&_=" + Date.now();
    let done = false;
    const finish = () => {
      if (done) return; done = true; clearTimeout(timer);
      const raw = String(window.v_hint || "");
      if (raw && raw !== "N") {
        const items = raw.split("^").map(x => x.split("~")).filter(p => p.length >= 3 && (p[0] === "sh" || p[0] === "sz") && /^\d{6}$/.test(p[1]) && (!p[4] || p[4].includes("GP-A")));
        const mbItems = items.filter(p => /^(60|00)\d{4}$/.test(p[1]));
        if (mbItems.length) {
          const exact = mbItems.find(p => p[1] === kw || p[2] === kw) || mbItems[0];
          return resolve({ ok: true, code: exact[1], name: exact[2] });
        }
        if (items.length) {
          const other = items.find(p => p[2] === kw) || items[0];
          const bTxt = other[1].startsWith("30") ? "创业板" : (other[1].startsWith("688") ? "科创板" : "非主板");
          return resolve({ ok: false, reason: `${other[2]}(${other[1]})属${bTxt}，本系统仅做沪深主板(60/00)` });
        }
      }
      resolve(null);
    };
    const timer = setTimeout(finish, 3800);
    sc.onload = finish; sc.onerror = finish;
    document.body.appendChild(sc);
  });
  if (qqRes) return qqRes;
  // 3) 兜底：腾讯 Smartbox 未命中或超时，自动切东财搜索接口补捞，彻底杜绝“3只丢1只”！
  const emRes = await resolveByEastmoneySuggest(kw);
  return emRes || { ok: false, reason: `未识别「${kw}」` };
}
function switchDiagnoseTab(tab) {
  const isImg = (tab === "img");
  const t1 = document.getElementById("diagTabText"), t2 = document.getElementById("diagTabImg");
  const p1 = document.getElementById("diagPaneText"), p2 = document.getElementById("diagPaneImg");
  if (t1) t1.classList.toggle("active", !isImg);
  if (t2) t2.classList.toggle("active", isImg);
  if (p1) p1.style.display = isImg ? "none" : "block";
  if (p2) p2.style.display = isImg ? "block" : "none";
}
function fetchQtBatchPromise(codes) {
  return new Promise(resolve => {
    const clean = Array.from(new Set((codes || []).map(c => String(c).trim()).filter(Boolean)));
    if (!clean.length) return resolve({});
    const syms = clean.map(c => getPrefix(c) + c);
    const sc = document.createElement("script");
    sc.charset = "gbk";
    let done = false;
    const finish = () => {
      if (done) return; done = true; clearTimeout(timer);
      try { sc.remove(); } catch (_) {}
      const out = {};
      clean.forEach(c => {
        const raw = window["v_" + getPrefix(c) + c];
        if (!raw) return;
        const p = raw.split("~");
        if (p.length < 40) return;
        const px = parseFloat(p[3]), prev = parseFloat(p[4]), openP = parseFloat(p[5]), vol = parseFloat(p[6]);
        const hi = parseFloat(p[33]), lo = parseFloat(p[34]), amtW = parseFloat(p[37]), hsl = parseFloat(p[38]), mv = parseFloat(p[44]);
        const pe = parseFloat(p[39]), pb = parseFloat(p[46]);
        if (px > 0) {
          out[c] = {
            name: (p[1] || "").trim(), price: px, prev: prev > 0 ? prev : px,
            open: openP > 0 ? openP : px, high: hi > 0 ? hi : px, low: lo > 0 ? lo : px,
            chg: prev > 0 ? Math.round((px - prev) / prev * 10000) / 100 : 0,
            vol: isNaN(vol) ? 0 : vol, amtWan: isNaN(amtW) ? 0 : amtW, hsl: isNaN(hsl) ? 0 : hsl,
            mv: isNaN(mv) ? 0 : Math.round(mv), pe: isNaN(pe) ? null : pe, pb: isNaN(pb) ? null : pb,
          };
        }
      });
      resolve(out);
    };
    const timer = setTimeout(finish, 3600);
    sc.onload = finish; sc.onerror = finish;
    sc.src = "https://qt.gtimg.cn/q=" + syms.join(",") + "&_=" + Date.now();
    document.head.appendChild(sc);
  });
}

let PENDING_OCR_FILE = null;
let OCR_AUTO_SUBMIT_ON_PICK = false;

function resetOcrPickerUi() {
  PENDING_OCR_FILE = null;
  OCR_AUTO_SUBMIT_ON_PICK = false;
  const pvBox = document.getElementById("ocrPreviewBox");
  const pvImg = document.getElementById("ocrPreviewImg");
  const dropT = document.getElementById("ocrDropTitle");
  if (pvBox) pvBox.classList.remove("show");
  if (pvImg) pvImg.src = "";
  if (dropT) dropT.textContent = "点此选择股票截图 / 拍照识股";
}

function openDiagnoseModal(tab="text") {
  const inp = document.getElementById("addInput");
  if (inp) inp.value = "";
  resetOcrPickerUi();
  openModal("addModal");
  switchDiagnoseTab(tab);
  if (tab === "text" && inp) {
    requestAnimationFrame(() => { setTimeout(() => { try { inp.focus(); } catch (_) {} }, 60); });
  }
}
function openAddModal() { openDiagnoseModal("text"); }

// 极速并发解析：6位代码一次性批量查腾讯，中文名并发查东财建议（失败自动兜底腾讯Smartbox）
async function resolveTokensUltraFast(tokens) {
  const cleanTokens = tokens.map(t => String(t || "").trim().replace(/^[\d一二三四五六七八九十]+[\.、\)）]/, "").replace(/^(sh|sz|SH|SZ)/, "").trim()).filter(Boolean);
  const codeTokens = [];
  const nameTokens = [];
  const failedReasons = [];
  const seenRaw = new Set();
  cleanTokens.forEach(kw => {
    if (seenRaw.has(kw)) return;
    seenRaw.add(kw);
    if (/^\d{6}$/.test(kw)) {
      if (/^(60|00)\d{4}$/.test(kw)) codeTokens.push(kw);
      else {
        const bTxt = kw.startsWith("30") ? "创业板" : (kw.startsWith("688") ? "科创板" : "非主板");
        failedReasons.push(`${kw}属${bTxt}，仅支持沪深主板(60/00)`);
      }
    } else {
      nameTokens.push(kw);
    }
  });

  const resolved = [], seenCode = new Set();
  const [qtCodeMap, emNameResults] = await Promise.all([
    codeTokens.length ? fetchQtBatchPromise(codeTokens) : Promise.resolve({}),
    Promise.all(nameTokens.map(async kw => ({ kw, res: await resolveByEastmoneySuggest(kw) })))
  ]);

  codeTokens.forEach(c => {
    const q = qtCodeMap[c];
    if (q && q.name) {
      if (!seenCode.has(c)) { seenCode.add(c); resolved.push({ code: c, name: q.name, qt: q }); }
    } else {
      failedReasons.push(`未查到主板代码 ${c}`);
    }
  });

  const fallbackNames = [];
  emNameResults.forEach(({ kw, res }) => {
    if (res && res.ok) {
      if (!seenCode.has(res.code)) { seenCode.add(res.code); resolved.push({ code: res.code, name: res.name }); }
    } else if (res && res.ok === false) {
      failedReasons.push(res.reason || `跳过「${kw}」`);
    } else {
      fallbackNames.push(kw);
    }
  });

  for (const kw of fallbackNames) {
    const res = await resolveStockBySmartbox(kw);
    if (res && res.ok) {
      if (!seenCode.has(res.code)) { seenCode.add(res.code); resolved.push({ code: res.code, name: res.name }); }
    } else {
      failedReasons.push((res && res.reason) ? res.reason : `未识别「${kw}」`);
    }
  }
  return { resolved, failedReasons };
}

// 统一核心：将一批股票极速加入「🩺 一键智选」并立即弹出多股切换详情对话框（不跑后台计算！）
async function ingestStocksToSmartAndOpen(resolvedList, failedReasons=[], skipCloudPoolSync=false) {
  const allNewCodes = resolvedList.map(x => String(x.code).trim()).filter(Boolean);
  if (!allNewCodes.length) return;
  const needQtCodes = resolvedList.filter(x => !x.qt).map(x => String(x.code).trim());
  const extraQt = needQtCodes.length ? await fetchQtBatchPromise(needQtCodes) : {};
  const qtMap = {};
  resolvedList.forEach(x => { if (x.qt) qtMap[String(x.code).trim()] = x.qt; });
  Object.assign(qtMap, extraQt);

  const today = getEffectiveTradeDate() || getBjPartsNow().dateStr;
  const rows = STATE.rows || (STATE.rows = []);
  const byCode = {};
  rows.forEach(r => { byCode[String(r.code).trim()] = r; });

  resolvedList.forEach(s => {
    const c = String(s.code).trim();
    const q = qtMap[c] || null;
    if (byCode[c]) {
      if (!isRowManualOnly(byCode[c])) {
        byCode[c].source = "smart";
        byCode[c].group = "一键智选";
      }
      if (q) {
        byCode[c].price = q.price;
        byCode[c].change_pct = q.chg;
        byCode[c].hsl = q.hsl;
        byCode[c].day_open = q.open;
        byCode[c].day_high = q.high;
        byCode[c].day_low = q.low;
        if (q.amtWan > 0) { byCode[c].raw_amt_wan = q.amtWan; byCode[c].amt_wan = q.amtWan; }
      }
      if (!CHARTS_MAP[c] && !(Number(byCode[c].focus_score || 0) > 0)) {
        byCode[c].need_calc = true;
      }
    } else {
      const px = q ? q.price : 0;
      const dipPx = px > 0 ? Math.round(px * 0.985 * 100) / 100 : 0;
      const stopPx = dipPx > 0 ? Math.round(dipPx * 0.955 * 100) / 100 : 0;
      const liveVwap = (q && q.vol > 0 && q.amtWan > 0) ? Math.round(((q.amtWan * 10000.0) / (q.vol * 100.0)) * 100) / 100 : px;
      const stub = {
        code: c, name: (q && q.name) || s.name || c, group: "一键智选", source: "smart",
        added_date: today, tech_date: STATE.tech_date || today, tech_close: px,
        day_open: q ? q.open : px, day_high: q ? q.high : px, day_low: q ? q.low : px,
        pool_type: "DIAG", matched_engines: [], v98_tag: "一键智选·待点计算",
        hit_summary: "⏳ 待点计算", real_industry: "",
        mv: q ? q.mv : 0, price: px, change_pct: q ? q.chg : 0, hsl: q ? q.hsl : 0,
        raw_amt_wan: q ? q.amtWan : 0, amt_wan: q ? q.amtWan : 0,
        vwap: liveVwap, live_vwap: liveVwap, vwap_hold: px >= liveVwap,
        pe_ttm: q ? q.pe : null, pb: q ? q.pb : null, is_loss: Boolean(q && q.pe !== null && q.pe < 0),
        focus_score: 0, rank_score: 0, lights: 0, need_calc: true,
        zones: {
          dip_px: dipPx, stop_line: stopPx,
          buy_lo: Math.round(dipPx * 0.992 * 100) / 100, buy_hi: Math.round(dipPx * 1.006 * 100) / 100,
          sell_lo: Math.round(dipPx * 1.035 * 100) / 100, sell_hi: Math.round(dipPx * 1.060 * 100) / 100,
        },
        why_pick: "已秒速加入「一键智选」，实时现价/分时/板块简介已可直接查看；点击弹窗顶部「🧮 开始计算」后才会触发后台四联图与评分。",
        core_risk: "尚未进行后台日K四图计算与老王验资，请点击计算按钮后再做买卖参考。",
      };
      rows.unshift(stub);
      byCode[c] = stub;
    }
  });

  recomputeAndSortAll();
  USER_CHOSE_TAB = true;
  VIEW_TAB = "manual_smart";
  renderTable();
  fetchIndustriesForPool();
  fetchAnnouncementsForPool();

  // 把新加入的股票置顶 + 保留「一键智选」里全部股票一起放进顶部切换栏并持久化，方便连续加股后再统一计算！
  const existingSmartCodes = getRowsForTab("smart").map(r => String(r.code).trim()).filter(Boolean);
  const prevNav = Array.isArray(MODAL_NAV_CODES) ? MODAL_NAV_CODES : [];
  MODAL_NAV_CODES = Array.from(new Set(allNewCodes.concat(existingSmartCodes).concat(prevNav)));
  MODAL_NAV_TITLE = "🩺 一键智选";
  saveSmartBatchState(MODAL_NAV_CODES, MODAL_NAV_TITLE);
  const skipTip = failedReasons.length ? `（另跳过${failedReasons.length}项）` : "";
  showGlobalRefresh(`⚡ 已加入诊股 +${allNewCodes.length}只${skipTip}，手机本地 0.3 秒直算四联图中...`, "fast", 4500, false);
  openStockModal(allNewCodes[0], "brief");
  if (allNewCodes.length > 1) {
    runLocalFourChartsBatch(allNewCodes.slice(1), false);
  }

  // 后台静默同步写入 stock_pool.json（绝不卡 UI、绝不触发 GitHub Actions 计算！）
  if (!skipCloudPoolSync && getPat() && REPO) {
    ghUpdateJsonWithRetry("stock_pool.json", pool => {
      const list = Array.isArray(pool) ? pool : [], mp = {};
      list.forEach(x => { mp[String(x.code).trim()] = x; });
      resolvedList.forEach(s => {
        const c = String(s.code).trim();
        if (!mp[c]) {
          list.unshift({ code: c, name: s.name || c, group: "一键智选", source: "smart", added_date: today });
          mp[c] = list[0];
        } else if (mp[c].source !== "manual") {
          mp[c].source = "smart";
          mp[c].group = "一键智选";
        }
      });
      return list;
    }, `一键智选秒入 ${resolvedList.length} 只（未算待计算）`, []).then(() => persistStateToGitHub()).catch(err => console.log("一键智选静默同步跳过:", err.message));
  }
}

async function submitAddStocks() {
  const raw = document.getElementById("addInput").value.trim();
  if (!raw) return alert("请输入股票名称或6位代码");
  const btn = document.getElementById("btnDoAdd"); btn.disabled = true; btn.textContent = "秒速识别中...";
  try {
    const tokens = raw.split(/[\s,，、;；\n\/|]+/).map(x => x.trim()).filter(Boolean);
    const { resolved, failedReasons } = await resolveTokensUltraFast(tokens);
    if (!resolved.length) return alert("未能识别有效沪深主板(60/00)股票：\n• " + failedReasons.join("\n• "));
    if (failedReasons.length > 0) {
      const okNames = resolved.map(x => `${x.name}(${x.code})`).join("、");
      alert(`已识别 ${resolved.length} 只主板股：${okNames}\n\n以下 ${failedReasons.length} 项未加入（点击确定立刻弹出对话框）：\n• ${failedReasons.join("\n• ")}`);
    }
    closeModal("addModal");
    await ingestStocksToSmartAndOpen(resolved, failedReasons, false);
  } catch (e) { showStatus("❌ 一键智选失败：" + esc(explainGhError(e)), "err"); }
  finally { btn.disabled = false; btn.textContent = "⚡ 0.3秒本地诊股并打开"; }
}

function triggerFilePick(autoSubmit=false) {
  OCR_AUTO_SUBMIT_ON_PICK = Boolean(autoSubmit);
  const inp = document.getElementById("ocrFileInput");
  if (inp) { inp.value = ""; inp.click(); }
}

function compressImageToB64(file) {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => {
      const maxW = 1400; let w = img.width, h = img.height;
      if (w > maxW) { h = Math.round(h * maxW / w); w = maxW; }
      const canvas = document.createElement("canvas"); canvas.width = w; canvas.height = h;
      canvas.getContext("2d").drawImage(img, 0, 0, w, h);
      resolve(canvas.toDataURL("image/jpeg", 0.85).split(",")[1]);
    };
    img.onerror = () => reject(new Error("图片读取失败"));
    img.src = URL.createObjectURL(file);
  });
}

function handleOcrFile(ev) {
  const file = ev.target.files && ev.target.files[0];
  if (!file) { OCR_AUTO_SUBMIT_ON_PICK = false; return; }
  PENDING_OCR_FILE = file;
  const pvBox = document.getElementById("ocrPreviewBox");
  const pvImg = document.getElementById("ocrPreviewImg");
  const pvMeta = document.getElementById("ocrPreviewMeta");
  const dropT = document.getElementById("ocrDropTitle");
  if (pvImg) pvImg.src = URL.createObjectURL(file);
  if (pvMeta) pvMeta.innerHTML = `<b>✅ 已选截图：</b>${esc(file.name || "手机图片")}<br><span style="color:#2563eb;">点下方「⚡ 0.3秒本地诊股并打开」立即识名弹出对话框</span>`;
  if (pvBox) pvBox.classList.add("show");
  if (dropT) dropT.textContent = "已选好截图（点此处可重新更换图片）";
  if (OCR_AUTO_SUBMIT_ON_PICK) {
    OCR_AUTO_SUBMIT_ON_PICK = false;
    submitOcrFastAdd();
  }
}

// 图片识股极速通路：只跑纯 OCR 识名称（绝不跑耗时的后台四图计算！），识完秒弹切换对话框，等你点计算再算！
async function runOcrOnlyWorkflowAndReadCodes(file) {
  const startTs = Date.now();
  const wf = await resolveWorkflowInfo();
  const wfId = wf.id;
  showGlobalRefresh("📷 正在上传截图并极速 OCR 识别股票名称（不跑后台计算）...", "fast", 0, false);
  await ghPutFile(`ocr_inbox/img_${Date.now()}.jpg`, await compressImageToB64(file), "一键智选：上传截图纯OCR识股");
  let usedOcrOnly = true;
  try {
    await ghReq(`actions/workflows/${wfId}/dispatches`, "POST", { ref: "main", inputs: { run_mode: "ocr_only" } });
  } catch (e) {
    if (e.status === 422) {
      usedOcrOnly = false;
      showGlobalRefresh("⚠️ 检测到工作流尚未升级 ocr_only，已自动降级兼容模式（建议覆盖最新 system.yml 提速）...", "busy", 0, false);
      await ghReq(`actions/workflows/${wfId}/dispatches`, "POST", { ref: "main", inputs: { run_mode: "ocr_and_watch" } });
    } else throw e;
  }
  for (let i = 0; i < 90; i++) {
    await new Promise(r => setTimeout(r, 1800));
    const sec = Math.round((Date.now() - startTs) / 1000);
    const runs = await ghReq(`actions/workflows/${wfId}/runs?per_page=1`);
    const run = (runs.workflow_runs || [])[0];
    if (!run || new Date(run.created_at).getTime() < startTs - 15000) {
      showGlobalRefresh(`📷 纯 OCR 识股排队中（${sec}秒 · 不做后台计算，识完秒弹对话框）...`, "fast", 0, false);
      continue;
    }
    if (run.status === "completed") {
      if (run.conclusion !== "success") throw new Error(`云端 OCR 任务失败（${run.conclusion}）`);
      if (!usedOcrOnly) {
        await Promise.all([syncLatestDataFromGh(), ensureChartsLoaded(true)]);
        const fromMeta = Array.isArray(STATE.last_ocr_codes) ? STATE.last_ocr_codes.map(x => String(x).trim()).filter(Boolean) : [];
        return { usedOcrOnly: false, items: fromMeta.map(c => ({ code: c, name: c })) };
      }
      // 优先读 docs/ocr_quick.json（ocr_only 模式专吐出的极简名称代码清单）
      let items = [];
      try {
        const qk = await ghGetRawJsonFile("docs/ocr_quick.json");
        if (qk && Array.isArray(qk.items) && qk.items.length) items = qk.items;
        else if (qk && Array.isArray(qk.codes) && qk.codes.length) items = qk.codes.map(c => ({ code: String(c).trim(), name: String(c).trim() }));
      } catch (_) {}
      if (!items.length) {
        try {
          const lr = await ghGetRawJsonFile("ocr_last_result.json");
          const rawBlob = JSON.stringify(lr || {});
          const seen = new Set();
          (rawBlob.match(/(?<!\d)(?:60|00)\d{4}(?!\d)/g) || []).forEach(c => {
            if (!seen.has(c)) { seen.add(c); items.push({ code: c, name: c }); }
          });
        } catch (_) {}
      }
      return { usedOcrOnly: true, items };
    }
    const stCn = run.status === "queued" ? "排队中" : "识字中";
    showGlobalRefresh(`📷 纯 OCR 识股${stCn}（${sec}秒 · 不算四图，识完立刻弹出对话框）...`, "fast", 0, false);
  }
  throw new Error("OCR 识别等待超时，请稍后重试");
}

async function submitOcrFastAdd() {
  if (!requirePat()) return;
  if (!PENDING_OCR_FILE) {
    triggerFilePick(true);
    return;
  }
  const file = PENDING_OCR_FILE;
  const btn = document.getElementById("btnDoOcrAdd");
  if (btn) { btn.disabled = true; btn.textContent = "极速识股中..."; }
  closeModal("addModal");
  try {
    const res = await runOcrOnlyWorkflowAndReadCodes(file);
    resetOcrPickerUi();
    const items = (res && Array.isArray(res.items)) ? res.items : [];
    if (!items.length) {
      showGlobalRefresh("⚠️ 未从截图中识别到有效的沪深主板(60/00)股票，请换清晰截图或直接输入文字", "err", 6000, false);
      return;
    }
    if (!res.usedOcrOnly) {
      const codes = items.map(x => String(x.code).trim()).filter(c => (STATE.rows || []).some(r => String(r.code).trim() === c));
      if (codes.length) {
        const existingSmart = getRowsForTab("smart").map(r => String(r.code).trim());
        MODAL_NAV_CODES = Array.from(new Set(codes.concat(existingSmart)));
        MODAL_NAV_TITLE = "🩺 一键智选";
        USER_CHOSE_TAB = true; VIEW_TAB = "smart"; renderTable();
        openStockModal(codes[0], "brief");
        showGlobalRefresh(`✅ 已识出 ${codes.length} 只并打开切换对话框！`, "done", 5000, false);
      }
      return;
    }
    // 纯 OCR 识出名称后，直接走与文字输入完全一致的秒入切换框流程（不提前计算！）
    await ingestStocksToSmartAndOpen(items, [], true);
  } catch (e) {
    showGlobalRefresh("❌ 图片识股失败：" + esc(explainGhError(e)), "err", 7000, false);
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = "⚡ 0.3秒本地诊股并打开"; }
  }
}
window.addEventListener("resize", () => {
  if (isAnyInputModalOpen()) return;
  ACTIVE_CHARTS.forEach(c => { try { c.resize(); } catch (_) {} });
  if (INTRADAY_CHART_INST) { try { INTRADAY_CHART_INST.resize(); } catch (_) {} }
  if (ZOOM_CHART_INST) { try { ZOOM_CHART_INST.resize(); } catch (_) {} }
});
(async () => {
  updateBindBtn();
  updateHighWinModeBtn();
  const savedBatch = loadSmartBatchState();
  if (savedBatch && Array.isArray(savedBatch.codes) && savedBatch.codes.length) {
    MODAL_NAV_CODES = savedBatch.codes;
    MODAL_NAV_TITLE = savedBatch.title || "🩺 一键智选";
  }
  const returnCode = peekReturnModalCode();
  if (returnCode) PROTECT_MODAL_CODE = returnCode;
  mergeCachedLaowangIntoState();
  ensureSmartRowsAndNavSurvive(returnCode || "");
  renderTable();
  const gotLw = await receiveLaowangFromHash();
  let reopened = false;
  if (returnCode && (STATE.rows || []).some(r => String(r.code).trim() === returnCode)) {
    saveReturnModalCode("");
    reopened = true;
    openStockModal(returnCode, "brief");
  }
  refreshLiveQuotes(false);
  startLiveLoop();
  setTimeout(() => { ensureChartsLoaded(false); fetchIndustriesForPool(); fetchAnnouncementsForPool(); fetchLiveNewsRadar(false); autoHealPendingLocalCalc(); }, 350);
  await syncLatestDataFromGh();
  if (returnCode && !reopened && (STATE.rows || []).some(r => String(r.code).trim() === returnCode)) {
    saveReturnModalCode("");
    openStockModal(returnCode, "brief");
  } else if (returnCode && !reopened) {
    saveReturnModalCode("");
  }
  if (gotLw && OPEN_CHART_CODE) updateOpenModalLiveDom();
})();
</script>
</body>
</html>
"""
# === V14.0 第三段结束，紧接着下面粘贴第四段 ===
FATAL_RISK_CODES = {1, 2, 3, 4, 5, 6, 7, 8, 13, 14, 26}
V14_MIN_TECH_SCORE = 50
V14_TIER1_POOLS = ("LOW_QI", "DI_TO_QI", "KW_RES", "BOX_BREAK")
V14_VALID_POOLS = ("LOW_QI", "DI_TO_QI", "KW_RES", "BOX_BREAK", "DRAGON", "COIL_PREP")
V14_MIN_TOTAL_SCORE = {
    "LOW_QI": 56,
    "DI_TO_QI": 56,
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
def calc_sh_ma20_status(idx_map, sh_close):
    """基于上证历史收盘价计算20日均线多空总闸（V14核心保命闸门）"""
    dates = sorted(idx_map.keys())
    closes = [float(idx_map[d][4]) for d in dates if float(idx_map[d][4] or 0) > 0]
    if len(closes) < 20:
        return round(float(sh_close or 0.0), 2), True
    ma20 = round(sum(closes[-20:]) / 20.0, 2)
    cur_c = float(sh_close or closes[-1])
    return ma20, bool(cur_c >= ma20)
def count_trade_days_between(d_old, d_new, idx_map):
    """精确计算两个交易日之间相隔的交易天数（0=同日，1=T+1次日，>=2已过T+1）"""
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
    """抓取个股所属板块、所属概念与公司简介（带缓存复写，失败静默返回 None）"""
    import requests
    c = str(code or "").strip()
    if not c:
        return None
    mkt = "SH" if c.startswith(("6", "9")) else "SZ"
    secu = f"{c}.{mkt}"
    hdr = {"User-Agent": "Mozilla/5.0", "Referer": "https://emweb.securities.eastmoney.com/"}
    concepts = []
    ind_str = fallback_ind or ""
    main_biz = ""
    brief = ""
    org_name = ""
    province = ""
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

INVALID_IND_SET = {"", "主板", "沪深主板", "深市主板", "沪市主板", "待识别", "未知", "精准宽基", "其他", "-", "--"}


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
    """东方财富免费行业板块主力净流入前8 + 失血倒数前5（免老王也能自动识别主线与失血板块）"""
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
    """V16.0 连续健康度技术底分（0~62分）：彻底消灭盘中轻微波动导致技术分暴跌成0、只剩老王35分的悬崖Bug！"""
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
    """停盘全时段保留当日及之后已抓的老王明暗盘、行情中枢、行业映射与3日广度历史"""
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
                    hub_obj.get("m")
                    or hub_obj.get("z")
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
                    "rank_score": rk_v,
                    "lw_mp": mp_v,
                    "lw_ap": ap_v,
                    "lw_ts": lts_v,
                    "date": lw_d or prev_td,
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
    """读取并消费前端提交的单票热插拔重算请求（只算指定代码，不拖累全池）"""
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


def extract_hit_summary_py(s_obj, res):
    """
    基于四图序列 s_obj 精准统计当日命中的中文信号个数与亮灯数，直接显示在表格总分下方：
    例：'3个启动 · 4灯亮' / '2个启动+1底 · 4灯亮' / '3个突破 · 5灯亮' / '无王牌信号 · 3灯亮'
    """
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
        if pt == "BOX_BREAK":
            parts.append("箱体倍阳")
        elif pt == "DRAGON":
            hc = int((res or {}).get("hit_cnt") or 2)
            parts.append(f"{hc}图强板")
        elif pt == "COIL_PREP":
            parts.append("蓄势待点火")

        if qi_n >= 1:
            parts.append(f"{qi_n}个启动")
        if tu_n >= 1:
            parts.append(f"{tu_n}个突破")
        if xi_n >= 1:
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
    if pt in ("LOW_QI", "DI_TO_QI", "KW_RES", "DRAGON"):
        hw = str((res or {}).get("hit_word") or "")
        hc = int((res or {}).get("hit_cnt") or 2)
        return f"{hc}图[{hw}] · {ln}灯亮"
    if pt == "BOX_BREAK":
        return f"箱体倍阳 · {ln}灯亮"
    if pt == "COIL_PREP":
        return f"蓄势待点火 · {ln}灯亮"
    return f"无王牌信号 · {ln}灯亮" 
def normalize_pool_type(res):
    pt = str(res.get("pool_type") or res.get("pool") or "DIAG")
    return pt if pt in ("LOW_QI", "DI_TO_QI", "KW_RES", "BOX_BREAK", "DRAGON", "COIL_PREP") else "DIAG"
def enrich_res_with_v14_tier1(res, tier1_hits):
    """将 V15.7 一梯队箱体倍阳成果注入标准四联图数据包"""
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
    dip_px = round(c_px * 0.985, 2) if c_px > 0 else float(best["buy_hi"])
    stop_v = round(dip_px * 0.955, 2)
    z_obj = dict(res.get("zones") or {})
    z_obj.update({
        "dip_px": dip_px,
        "stop_line": stop_v,
        "buy_lo": round(max(stop_v * 1.012, dip_px * 0.992), 2),
        "buy_hi": round(max(dip_px * 1.006, dip_px), 2),
        "sell_lo": round(dip_px * 1.030, 2),
        "sell_hi": round(dip_px * 1.060, 2),
        "buy_timing": f"V15.7买法2：次日开盘-3%~+1%内等踩-1.5%({dip_px:.2f})右侧拐头吃卖一，严禁盲挂死单接飞刀",
        "sell_timing": "👑V15.7卖10：-4.5%防针止损 / 冲+2.5%收+0.5%早保本 / 见雷落破撤 / 冲+6%锁+5% / T+3清 ｜ 🎯卖7：+3%卖半",
    })
    res["pool"] = pt
    res["pool_type"] = pt
    res["matched_engines"] = engs
    res["engine_scores"] = eng_scores
    res["focus_score"] = max(sc, int(res.get("focus_score") or 0))
    res["min_tech_score"] = V14_MIN_TECH_SCORE
    res["min_total_score"] = V14_MIN_TOTAL_SCORE.get(pt, 58)
    res["hit_word"] = best.get("hit_word", "箱体倍阳")
    res["hit_charts"] = best.get("reason") or res["hit_word"]
    res["v98_tag"] = f"一梯队[{res['hit_word']}]｜技分{res['focus_score']}"
    res["zones"] = z_obj
    res["price_xi"] = dip_px
    res["price_stop"] = stop_v
    res["tom_def"] = stop_v
    res["price_sell"] = z_obj["sell_hi"]
    res["why_pick"] = f"[V14第一梯队·双半场冠军] {best.get('reason', res['hit_word'])}，2年大数据防坑与给肉率全场领先"
    res["core_risk"] = f"严禁次日竞价/红盘追高！等踩-1.5%({dip_px:.2f})右侧拐头吃卖一；破-4.5%防针止损({stop_v:.2f})立刻认错"
    return res
def enrich_res_with_coil_prep(res, prep_hit):
    """将 V14.1 蓄势预备池（COIL_PREP）成果注入数据包，物理隔离不进精选"""
    if not res or not prep_hit:
        return res
    trig = float(prep_hit["trigger_price"])
    floor = float(prep_hit["box_floor"])
    sc = int(prep_hit.get("score", 46))
    z_obj = dict(res.get("zones") or {})
    z_obj.update({
        "is_prep": True,
        "trigger_price": trig,
        "box_floor": floor,
        "dip_px": trig,
        "stop_line": floor,
        "buy_lo": round(trig * 0.996, 2),
        "buy_hi": trig,
        "sell_lo": round(trig * 1.035, 2),
        "sell_hi": round(trig * 1.060, 2),
        "buy_timing": f"🔭 预备池暂不推荐买入：紧盯箱顶点火价 ≥{trig:.2f}（放量站上自动晋升箱体倍阳），严禁底部做小T",
        "sell_timing": f"🔴 跌破20日箱底红线 <{floor:.2f} 自动淘汰出池",
    })
    res["pool"] = "COIL_PREP"
    res["pool_type"] = "COIL_PREP"
    res["matched_engines"] = ["COIL_PREP"]
    res["engine_scores"] = {"COIL_PREP": sc}
    res["focus_score"] = sc
    res["min_tech_score"] = 46
    res["min_total_score"] = 46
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
    res["why_pick"] = f"[V14.1蓄势预备池·不进精选] {prep_hit.get('reason', '')}，提前放入雷达观察基本面与资金动向"
    res["core_risk"] = f"横盘不等于跌不动！严禁提前重仓死耗或底部做小T；跌破箱底红线({floor:.2f})立刻淘汰认错"
    return res
def apply_t1_dip_watch_protection(res, item):
    """冲突1止血核心：昨天选出的一梯队信号，今日T+1回踩绿盘时锁定保护，绝不降级误删！"""
    sig_pool = str(item.get("signal_pool") or "")
    sig_close = v98.to_float(item.get("signal_close"), 0.0)
    sig_stop = v98.to_float(item.get("signal_stop"), 0.0)
    sig_score = int(v98.to_float(item.get("signal_score"), 54))
    sig_date = str(item.get("signal_date") or "")
    sig_word = str(item.get("signal_word") or "箱体倍阳")
    sig_reason = str(item.get("signal_reason") or sig_word)
    dip_px = round(sig_close * 0.985, 2) if sig_close > 0 else round(float(res.get("close") or 0.0) * 0.985, 2)
    stop_v = round(dip_px * 0.955, 2)
    z_obj = dict(res.get("zones") or {})
    z_obj.update({
        "is_t1_watch": True,
        "sig_close": sig_close,
        "dip_px": dip_px,
        "stop_line": stop_v,
        "buy_lo": round(max(stop_v * 1.008, dip_px * 0.992), 2),
        "buy_hi": round(max(dip_px * 1.006, dip_px), 2),
        "sell_lo": round(dip_px * 1.035, 2),
        "sell_hi": round(dip_px * 1.060, 2),
        "buy_timing": f"🎯 T+1今日待低吸守护：以昨收({sig_close:.2f})计，回踩-1.5%绿买区({dip_px:.2f})承接低吸",
        "sell_timing": "👑V15.7卖10：-4.5%防针止损 / 冲+2.5%早保本 / 冲+6%锁+5% / T+3清 ｜ 🎯卖7：+3%卖半",
    })
    engs = list(res.get("matched_engines") or [])
    if sig_pool not in engs:
        engs.insert(0, sig_pool)
    res["pool"] = sig_pool
    res["pool_type"] = sig_pool
    res["is_t1_dip_watch"] = True
    res["signal_date"] = sig_date
    res["signal_close"] = sig_close
    res["signal_stop"] = stop_v
    res["matched_engines"] = engs
    res["focus_score"] = max(sig_score, int(res.get("focus_score") or 0))
    res["min_tech_score"] = V14_MIN_TECH_SCORE
    res["min_total_score"] = V14_MIN_TOTAL_SCORE.get(sig_pool, 58)
    res["hit_word"] = sig_word
    res["hit_charts"] = f"T+1守护｜昨({sig_date[5:]}) {sig_reason}"
    res["v98_tag"] = f"🎯 T+1低吸守护[{sig_word}]｜吸{dip_px:.2f}"
    res["zones"] = z_obj
    res["price_xi"] = dip_px
    res["price_stop"] = stop_v
    res["tom_def"] = stop_v
    res["why_pick"] = f"[T+1待低吸守护免删] 昨日({sig_date})触发一梯队{sig_word}(收{sig_close:.2f})，今日正是按买法D回踩-1.5%({dip_px:.2f})低吸的黄金窗口"
    res["core_risk"] = f"若今日开盘低开<-3.0%核按、放巨量砸穿绿区或破防针红线({stop_v:.2f})，立刻放弃不接飞刀"
    return res
def run_v14_dual_tier_screener(idx_map, stock_to_hy, is_live_intraday, from_open, use_flags):
    """V14.1 双梯队 + 蓄势预备池全主板扫描（15~500亿）"""
    use_box, use_gap, use_dragon, use_kw, use_prep = use_flags
    if is_live_intraday and from_open <= 0:
        print("9:25-9:29集合竞价期跳过全主板扫描，保留原池。", flush=True)
        return [], {"auction_skip": True, "market_breadth": None, "scan_ts": ""}
    ratio = v98.expected_vol_ratio(from_open) if is_live_intraday else 1.0
    is_early = is_live_intraday and (0 < from_open < 30)
    all_syms = v98.gen_mainboard_symbols()
    batches = [all_syms[i:i + 80] for i in range(0, len(all_syms), 80)]
    quotes = {}
    with ThreadPoolExecutor(max_workers=10) as ex:
        for res in ex.map(v98.fetch_qt_batch, batches):
            quotes.update(res)
    market_breadth = v98.calc_market_breadth(quotes)
    min_amt_gate = 60000000.0 if use_prep else 80000000.0
    candidates = []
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
        if pct_v < -4.0:
            continue
        is_zt_now = q["zt_price"] > 0 and q["close"] >= q["zt_price"] - 1e-4 and abs(q["close"] - q["high"]) < 1e-4
        if q["zt_price"] > 0 and q["high"] >= q["zt_price"] - 1e-4 and not is_zt_now:
            continue
        est_amt = q["amount"] / ratio if is_live_intraday else q["amount"]
        if (not is_zt_now) and est_amt < min_amt_gate:
            continue
        if (not is_zt_now) and q["turnover"] > 0:
            est_turn = (q["turnover"] / ratio) if is_live_intraday else q["turnover"]
            if est_turn < 1.2:
                continue  # V16.0精中选精：剔除日预估换手<1.2%的死水股
            if is_early and q["turnover"] >= 12.0:
                continue
            if (not is_early) and est_turn >= 20.0:
                continue
        candidates.append(q)
    print(
        f"V14.1双梯队+蓄势预备扫描(15-500亿) | 广度:{market_breadth['label']}(涨{market_breadth['up_ratio']}%/跌停{market_breadth['dt_cnt']}) | 精算:{len(candidates)}只",
        flush=True,
    )
    pick_kw_flags = (
        v98.env_flag("PICK_3_ACTIVE", True),
        v98.env_flag("PICK_2_ACTIVE", True),
        False,
        False,
    )
    def _quick_eval(q):
        df, _, has_real_amt = v98.fetch_daily_kline(q["symbol"], days=160, qfq=True)
        if df.empty or len(df) < 65:
            return None
        qd = q.get("date")
        if qd:
            live_row = {
                "date": qd, "open": q["open"], "high": q["high"], "low": q["low"],
                "close": q["close"], "vol": q["vol"], "amount": q["amount"],
                "turn_hist": q["turnover"] if q["turnover"] > 0 else float("nan"),
            }
            if df["date"].iloc[-1] == qd:
                for k, v in live_row.items():
                    df.iloc[-1, df.columns.get_loc(k)] = v
            elif qd > df["date"].iloc[-1]:
                df = v98.pd.concat([df, v98.pd.DataFrame([live_row])], ignore_index=True)
        mv = float(q.get("float_mv") or 50.0)
        peer_name, peer_map = v98.get_peer_benchmark(mv)
        s = v98.compute_v10_series(
            df=df, idx_map=idx_map, peer_close_map=peer_map, peer_name=peer_name,
            capital=q["capital"], is_valid_mb=True, is_live_intraday=is_live_intraday,
            from_open=from_open, has_real_amount=has_real_amt, chip_lookback=160,
        )
        i = s["n"] - 1
        is_loss = bool(q.get("is_loss", False))
        is_low_val = bool(q.get("is_low_val", False))
        t1_hits = []
        if use_box:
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
            return (q, kw_pool, kw_score, t1_hits, None)
        if t1_hits:
            best_sc = max(int(h["score"]) for h in t1_hits)
            return (q, t1_hits[0]["pool"], float(best_sc), t1_hits, None)
        if drg_pool is not None:
            return (q, drg_pool, drg_score, [], None)
        if use_prep:
            rp = v13.eval_coil_prep(s, i, mv=mv, is_loss=is_loss, is_low_val=is_low_val)
            if rp.get("passed"):
                return (q, "COIL_PREP", int(rp["score"]), [], rp)
        return None
    raw_hits = []
    with ThreadPoolExecutor(max_workers=10) as ex:
        futs = [ex.submit(_quick_eval, q) for q in candidates]
        for fut in as_completed(futs):
            r = fut.result()
            if r is not None:
                raw_hits.append(r)
    quotas = [("LOW_QI", 6), ("DI_TO_QI", 6), ("KW_RES", 6), ("BOX_BREAK", 4), ("DRAGON", 3), ("COIL_PREP", 6)]
    picked_tuples = []
    seen = set()
    counts = {}
    for p_key, lim in quotas:
        sub = [x for x in raw_hits if x[1] == p_key]
        sub.sort(key=lambda x: x[2], reverse=True)
        c_n = 0
        for item in sub:
            code = str(item[0]["code"]).strip()
            if code in seen:
                continue
            seen.add(code)
            picked_tuples.append(item)
            c_n += 1
            if c_n >= lim:
                break
        counts[p_key] = c_n
    full_picked = []
    if picked_tuples:
        def _build_full(tup):
            q, _, _, t1_hits, prep_hit = tup
            res, s_obj = v98.analyze_stock_v98(
                q, idx_map, stock_to_hy, is_live_intraday, from_open,
                True, pick_kw_flags, market_breadth, (True, True, False, False), return_series=True
            )
            if res:
                if s_obj is not None and isinstance(res.get("chart"), dict):
                    res["lifecycle_stage"] = v13.attach_lifecycle_marks_to_chart(
                        res["chart"], s_obj, mv=float(q.get("float_mv") or 50.0),
                        is_loss=bool(q.get("is_loss")), is_low_val=bool(q.get("is_low_val")),
                    )
                if t1_hits and normalize_pool_type(res) not in ("LOW_QI", "DI_TO_QI", "KW_RES"):
                    res = enrich_res_with_v14_tier1(res, t1_hits)
                elif prep_hit:
                    res = enrich_res_with_coil_prep(res, prep_hit)
                res["hit_summary"] = extract_hit_summary_py(s_obj, res)
            return res
        with ThreadPoolExecutor(max_workers=8) as ex:
            for res in ex.map(_build_full, picked_tuples):
                if res:
                    full_picked.append(res)
    print(
        f"V15.7王牌入池完成：四大王牌[低灯启 {counts.get('LOW_QI', 0)} / 底→启 {counts.get('DI_TO_QI', 0)} / 提纯共振 {counts.get('KW_RES', 0)}] ｜ 辅助[箱体 {counts.get('BOX_BREAK', 0)} / 龙头 {counts.get('DRAGON', 0)}] ｜ 预备池[{counts.get('COIL_PREP', 0)}]",
        flush=True,
    )
    return full_picked, {
        "market_breadth": market_breadth,
        "scan_ts": v98.get_bj_now().strftime("%Y-%m-%d %H:%M:%S"),
    }
def merge_screener_into_pool(pool, screen_items, trade_date, idx_map, clear_old_auto=False):
    if clear_old_auto:
        kept = []
        for x in pool:
            is_prot = (x.get("source") in ("manual", "smart")) or (x.get("group") == "一键智选") or (v98.to_float(x.get("hold_cost"), 0.0) > 0)
            is_t1_alive = (
                str(x.get("signal_pool") or "") in V14_TIER1_POOLS
                and count_trade_days_between(str(x.get("signal_date") or ""), trade_date, idx_map) == 1
            )
            if is_prot or is_t1_alive:
                kept.append(x)
        pool = kept
    by_code = {str(x.get("code", "")).strip(): x for x in pool}
    new_add = []
    grp_map = {
        "LOW_QI": "V15.7低灯启",
        "DI_TO_QI": "V15.7底→启",
        "KW_RES": "V15.7提纯共振",
        "BOX_BREAK": "V15.7箱体倍阳",
        "DRAGON": "V15.7低位龙头",
        "COIL_PREP": "V15.7蓄势预备",
    }
    for s in screen_items:
        code = str(s["code"]).strip()
        pt = normalize_pool_type(s)
        grp = grp_map.get(pt, "V14双梯队")
        t1_meta = {}
        if pt in V14_TIER1_POOLS:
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
                # 保护昨日已入池、今日正处于 T+1 买入窗口的股票：盘中重跑选股绝不把昨天的 signal_date 覆盖成今天！
                already_t1_today = (
                    str(item.get("signal_pool") or "") in V14_TIER1_POOLS
                    and count_trade_days_between(str(item.get("signal_date") or ""), trade_date, idx_map) == 1
                )
                if not already_t1_today:
                    item.update(t1_meta)
            if item.get("source") not in ("manual", "smart") and item.get("group") != "一键智选":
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
                "def_price": s.get("price_stop") or s.get("tom_def"),
                "res_price": s.get("price_sell") or s.get("tom_res"),
                **t1_meta,
            }
            new_add.append(entry)
            by_code[code] = entry
    merged = new_add + pool
    save_pool(merged)
    return merged
def calc_v14_signal_py(pt, focus_sc, mp_w, ap_w, raw_amt_wan, has_risk, is_manual, is_holding, sh_bull20, market_breadth, dip_px, hit_word, is_quasi=False, vwap_hold=True, time_phase="AFTER_HOURS", is_t1_watch=False, trig_px=0.0, box_floor=0.0, cur_px=0.0, is_loss=False):
    keep_pfx = "💼 持仓守护" if is_holding else "📌 自选保留"
    if has_risk:
        return (f"{keep_pfx}·风控预警", "触发硬排雷，立刻看红止损", True, 0) if is_manual else ("❌ 踢出·风控排雷", "触发硬排雷淘汰", False, 0)
    if pt not in V14_VALID_POOLS:
        return (f"{keep_pfx}·区间体检", "非V14双梯队形态", True, 0) if is_manual else ("❌ 踢出·非双梯队", "已证伪形态停用", False, 0)
    if pt == "COIL_PREP":
        if is_loss or (box_floor > 0 and cur_px > 0 and cur_px < box_floor):
            return (f"{keep_pfx}·破箱底", "跌破箱底红线", True, 0) if is_manual else ("❌ 踢出·破箱底淘汰", f"跌破箱底{box_floor:.2f}移出预备池", False, 0)
        return (f"🔭 蓄势待点火(≥{trig_px:.2f})", f"单列观察·不进精选｜放量破箱顶{trig_px:.2f}自动晋升箱体倍阳，破箱底{box_floor:.2f}淘汰，严禁底部做小T", True, 0)
    if (not is_manual) and focus_sc < V14_MIN_TECH_SCORE:
        return ("❌ 踢出·技分不足54", f"技术分{focus_sc}<54分淘汰", False, 0)
    is_div = bool(isinstance(market_breadth, dict) and market_breadth.get("is_diverge"))
    if (not is_manual) and (not sh_bull20):
        return ("🚫 大盘破20线·锁死绿买区", "上证跌破20日线强制空仓禁买", True, 0)
    if (not is_manual) and is_div:
        return ("🚫 分化绞肉机·锁死绿买区", "分化市禁开新仓等暖盘", True, 0)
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
    if pt in V14_TIER1_POOLS:
        nm_map = {
            "LOW_QI": "👑 低灯启",
            "DI_TO_QI": "🔥 底→启",
            "KW_RES": f"⚡ 提纯[{hit_word or '共振'}]",
            "BOX_BREAK": "📦 箱体倍阳",
        }
        nm = nm_map.get(pt, pt)
        if lw_trap:
            return (f"{keep_pfx}·防诱多", "老王明拉暗砸", True, 0) if is_manual else ("❌ 踢出·王牌诱多", "老王明拉暗砸淘汰", False, 0)
        if has_lw and tot < 0 and has_amt and abs(tot_pct) >= 1.8:
            return (f"{keep_pfx}·主力出逃", "老王大额流出", True, 0) if is_manual else ("❌ 踢出·主力出逃", "老王大额净流出淘汰", False, 0)
        pos = 25 if pt in ("LOW_QI", "DI_TO_QI", "KW_RES") else (20 if pt == "BOX_BREAK" else 15)
        lw_txt = "老王双入" if lw_res else ("老王暗吸" if lw_xi else ("资金平稳" if has_lw else "纯技术过线"))
        if is_t1_watch:
            if cur_px > 0 and cur_px <= dip_px * 1.006:
                return (f"🏆 {nm}·T+1绿区低吸({pos}%)", f"[T+1守护触发] 已回踩昨收-1.5%绿区({dip_px:.2f})｜{lw_txt}", True, pos)
            return (f"🎯 {nm}·T+1盯绿区({dip_px:.2f})", f"[T+1守护免删] 昨日信号今日开盘-3%~+1%内等回踩-1.5%({dip_px:.2f})低吸｜{lw_txt}", True, pos)
        return (f"🏆 {nm}·明日绿区吸({pos}%)", f"[V15.7主力] {lw_txt}｜明日开盘-3%~+1%内等踩-1.5%({dip_px:.2f})右侧拐头吃卖一，👑卖10/🎯卖7", True, pos)
    if not has_lw:
        return (f"⏳ 待老王验资·{hit_word or pt}", f"二梯队技分{focus_sc}过线，待老王终审", True, 0)
    if lw_trap:
        return (f"{keep_pfx}·防诱多", "老王明拉暗砸", True, 0) if is_manual else ("❌ 踢出·诱多出货", "老王明拉暗砸淘汰", False, 0)
    if pt == "DRAGON":
        if lw_res or (lw_xi and not is_quasi):
            return ("🚀 二梯队龙头·绿区跟(15%)", f"[V14二梯队] 老王真金确认｜次日不追高，回踩绿区({dip_px:.2f})轻跟", True, 15)
        return (f"{keep_pfx}·龙资偏弱", "资金不足", True, 0) if is_manual else ("❌ 踢出·龙资不足", "二梯队龙头资金未达标", False, 0)
    if time_phase in ("INTRADAY", "TAIL_CONFIRM") and (not vwap_hold):
        return (f"{keep_pfx}·破均价", "跌破分时均价", True, 0) if is_manual else ("❌ 踢出·破分时均价", "实时破均价淘汰", False, 0)
    if lw_res or lw_xi:
        p = 15 if lw_res else 10
        return (f"✅ 二梯队共振·绿区吸({p}%)", f"[V14二梯队] 老王真金确认｜次日回踩-1.5%绿区({dip_px:.2f})低吸", True, p)
    return (f"{keep_pfx}·资金背离", "资金背离", True, 0) if is_manual else ("❌ 踢出·资金背离", "老王资金未达标淘汰", False, 0)
def is_buyable_action(row) -> bool:
    if row.get("pool_type") == "COIL_PREP":
        return False
    s = str(row.get("signal") or "")
    if any(k in s for k in ("🔭", "🚫", "🟡", "🟠", "⏳", "❌", "⚠️", "🚨", "🛑", "📌", "💼")):
        return False
    return any(k in s for k in ("🏆", "🎯", "🔥", "✅", "⚡", "🚀"))
def tier_group_py(row) -> int:
    s = str(row.get("signal") or "")
    if is_buyable_action(row):
        return 7 if row.get("pool_type") in V14_TIER1_POOLS else 6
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
    data_str = json.dumps(state_obj, ensure_ascii=False).replace("</", "<\\/")
    page = (
        HTML_TEMPLATE
        .replace("__REPO_FULL_NAME__", GITHUB_REPO)
        .replace("__INITIAL_DATA_JSON__", data_str)
    )
    with open(HTML_OUT, "w", encoding="utf-8") as f:
        f.write(page)
    print(f"✅ 已静默生成 V15.6 四大王牌+3日广度+蓄势预备池驾驶舱 {HTML_OUT}、{DATA_OUT} 与 {CHARTS_OUT}（选股绝不发钉钉）", flush=True)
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
    sh_ma20, sh_bull20 = calc_sh_ma20_status(idx_map, idx_info["close"])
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
    # 独立持仓保险箱三重兜底：优先读 holdings.json，同时合并 stock_pool.json 与上一次 docs/data.json 里的持仓，彻底杜绝更新代码或并发覆盖丢持仓！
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
                "code": _c, "name": str(_hv.get("name") or _c),
                "group": "手动自选", "source": "manual",
                "added_date": str(_hv.get("hold_date") or trade_date),
                "hold_cost": round(_hc, 3),
                "hold_peak": round(v98.to_float(_hv.get("hold_peak"), _hc), 3),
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
    do_screen = (RUN_MODE == "screen_and_watch") or (EVENT_NAME == "schedule")
    # 提速关键：单票热插拔极速模式直接跳过全量东财探活+3大宽基预加载，按需拉取仅需的1个对标指数！
    if do_screen or (not diag_req_codes and not ocr_info):
        stock_to_hy = v98.fetch_em_industry_maps()
    else:
        stock_to_hy = {}
    if do_screen:
        picked, stat = run_v14_dual_tier_screener(
            idx_map, stock_to_hy, is_live_intraday, from_open, use_flags=use_flags
        )
        if stat.get("market_breadth"):
            market_breadth = stat["market_breadth"]
        if stat.get("scan_ts"):
            scan_ts = stat["scan_ts"]
        if not stat.get("auction_skip"):
            for s in picked:
                precomputed[s["code"]] = s
            pool = merge_screener_into_pool(pool, picked, trade_date, idx_map, clear_old_auto=CLEAR_OLD_AUTO)
    # 维护最近 5 日主板涨跌广度历史并计算 V15.6 3日广度均线 (MA3_UP)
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
    last_ocr_codes = []
    if ocr_info:
        ocr_added = "、".join(str(x) for x in (ocr_info.get("added") or [])) or "无"
        print(f"截图识股新入池：{ocr_added}", flush=True)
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
            "update_time": now_str, "trade_date": trade_date, "tech_date": trade_date, "tech_ts": now_full_ts,
            "scan_ts": scan_ts, "lw_date": trade_date, "lw_hub": prev_lw_hub, "time_phase": time_phase,
            "vol_ratio": round(float(vol_ratio), 4), "sh_close": f"{idx_info['close']:.2f}",
            "sh_pct": f"{idx_info['pct']:+.2f}", "sh_ma20": sh_ma20, "sh_bull20": sh_bull20,
            "env": env_txt, "market_breadth": market_breadth, "breadth_history": br_hist, "data_src": idx_info["src"],
            "hy_cover": "0/0", "lw_status": "空池", "rows": [],
        }, {})
        return
    # 单票热插拔极速模式：若是单票诊断(diag_req.json)或截图OCR增量识股且今日旧数据已存在，只算这几只、其他票直接沿用缓存！
    fast_target_codes = set()
    if not do_screen:
        if diag_req_codes:
            fast_target_codes.update(diag_req_codes)
        elif last_ocr_codes:
            fast_target_codes.update(last_ocr_codes)
    # V16.0 外网免费数据源自动补齐：东财真实行业 + 东财板块资金主线/失血（彻底消灭「主板」占位词和假抱团）
    miss_ind_codes = [
        str(x.get("code") or "").strip()
        for x in pool
        if not is_valid_industry_py(prev_ind_map.get(str(x.get("code") or "").strip(), "") or str(x.get("real_industry") or ""))
    ]
    if miss_ind_codes:
        fetched_inds = fetch_em_industry_batch(miss_ind_codes)
        if fetched_inds:
            prev_ind_map.update(fetched_inds)
            for x in pool:
                c_i = str(x.get("code") or "").strip()
                if c_i in fetched_inds:
                    x["real_industry"] = fetched_inds[c_i]
            print(f"已通过东财免费接口补齐 {len(fetched_inds)} 只股票真实行业分类。", flush=True)
    if not (isinstance(prev_lw_hub, dict) and prev_lw_hub.get("top") and prev_lw_hub.get("bot")):
        em_top8, em_bot5 = fetch_em_sector_flow_top_bot()
        if em_top8 or em_bot5:
            prev_lw_hub = dict(prev_lw_hub) if isinstance(prev_lw_hub, dict) else {"d": trade_date, "ts": now_full_ts}
            if not prev_lw_hub.get("top"):
                prev_lw_hub["top"] = em_top8
            if not prev_lw_hub.get("bot"):
                prev_lw_hub["bot"] = em_bot5
            prev_lw_hub["d"] = trade_date
            prev_lw_hub["ts"] = prev_lw_hub.get("ts") or now_full_ts
            print(f"已通过东财免费接口补齐板块主线前{len(em_top8)} / 失血前{len(em_bot5)}。", flush=True)

    # 锁定昨日战力分与昨日老王数据到 stock_pool.json，确保今日 T+1 低开绝不掉分！
    _t1_lock_dirty = False
    for x in pool:
        c_x = str(x.get("code") or "").strip()
        if str(x.get("signal_pool") or "") in V14_TIER1_POOLS and count_trade_days_between(str(x.get("signal_date") or ""), trade_date, idx_map) == 1:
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
                    print(f"⚡ 开启单票热插拔极速模式：仅重算 {sorted(fast_target_codes)}（共 {len(fast_target_codes)} 只），其余 {len(prev_rows_by_code)} 只沿用当日缓存！", flush=True)
        except Exception:
            use_fast_incremental = False

    if use_fast_incremental:
        fetch_codes = sorted({str(item["code"]).strip() for item in pool if (str(item["code"]).strip() in fast_target_codes) or (str(item["code"]).strip() not in prev_rows_by_code)})
        qt_map = v98.fetch_qt_batch([v98.code_to_symbol(c) for c in fetch_codes]) if fetch_codes else {}
    else:
        symbols = [v98.code_to_symbol(item["code"]) for item in pool]
        qt_map = v98.fetch_qt_batch(symbols)
    need_calc = []
    item_by_code = {}
    for item in pool:
        code = str(item["code"]).strip()
        item_by_code[code] = item
        if use_fast_incremental and (code not in fast_target_codes) and (code in prev_rows_by_code):
            continue
        if code not in precomputed:
            q = qt_map.get(v98.code_to_symbol(code))
            if q:
                need_calc.append((q, item))
    if need_calc:
        print(f"使用 V14.1 引擎计算池内 {len(need_calc)} 只股票四联图、T+1低吸守护与蓄势预备状态...", flush=True)
        pick_kw_flags = (True, True, False, False)
        def _calc_pool_one(pair):
            q, item = pair
            res, s_obj = v98.analyze_stock_v98(
                q, idx_map, stock_to_hy, is_live_intraday, from_open,
                True, pick_kw_flags, market_breadth, (True, True, False, False), return_series=True
            )
            if not res:
                return None
            mv_q = float(q.get("float_mv") or 50.0)
            is_l_q = bool(q.get("is_loss", False))
            is_lv_q = bool(q.get("is_low_val", False))
            t1_hits, prep_hit = [], None
            if s_obj is not None:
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
            # T+1 待低吸守护最高优先：昨日触发的一梯队信号，今日正是可买窗口，绝不被今日重算提前return抹掉！
            sig_pool = str(item.get("signal_pool") or "")
            sig_date = str(item.get("signal_date") or "")
            if sig_pool in V14_TIER1_POOLS and count_trade_days_between(sig_date, trade_date, idx_map) == 1:
                res = apply_t1_dip_watch_protection(res, item)
                res["hit_summary"] = extract_hit_summary_py(s_obj, res)
                return res
            if t1_hits and normalize_pool_type(res) not in ("LOW_QI", "DI_TO_QI", "KW_RES"):
                t1_hits.sort(key=lambda x: (1 if x["pool"] == "BOX_BREAK" else 0, int(x.get("score", 0))), reverse=True)
                res = enrich_res_with_v14_tier1(res, t1_hits)
                res["hit_summary"] = extract_hit_summary_py(s_obj, res)
                return res
            if prep_hit and normalize_pool_type(res) == "DIAG":
                res = enrich_res_with_coil_prep(res, prep_hit)
                res["hit_summary"] = extract_hit_summary_py(s_obj, res)
                return res
            res["hit_summary"] = extract_hit_summary_py(s_obj, res)
            return res
        with ThreadPoolExecutor(max_workers=8) as ex:
            futs = [ex.submit(_calc_pool_one, pair) for pair in need_calc]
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
        if use_fast_incremental and (code not in fast_target_codes) and (code in prev_rows_by_code):
            cached_r = dict(prev_rows_by_code[code])
            if item.get("source") == "smart" or item.get("group") == "一键智选":
                cached_r["source"] = "smart"
                cached_r["group"] = "一键智选"
            elif item.get("source") == "manual":
                cached_r["source"] = "manual"
                cached_r["group"] = item.get("group", "手动自选")
            if v98.to_float(item.get("hold_cost"), 0.0) > 0:
                cached_r["hold_cost"] = round(v98.to_float(item.get("hold_cost"), 0.0), 3)
                if cached_r.get("source") != "smart":
                    cached_r["source"] = "manual"
            if cached_r.get("lw_mingpan") is not None or cached_r.get("lw_anpan") is not None:
                lw_kept += 1
            if cached_r.get("hy_ok"):
                peer_ok_cnt += 1
            rows.append(cached_r)
            if code in prev_charts_map:
                charts_map[code] = prev_charts_map[code]
            continue
        sym = v98.code_to_symbol(code)
        rt = qt_map.get(sym)
        res = precomputed.get(code)
        if not rt and not res:
            continue
        # 清理超过 T+1 的过期一梯队信号标记
        if item.get("signal_pool") and count_trade_days_between(str(item.get("signal_date") or ""), trade_date, idx_map) >= 2:
            for k in ("signal_pool", "signal_date", "signal_close", "signal_score", "signal_stop", "signal_word", "signal_reason", "signal_rank_score", "signal_lw_mp", "signal_lw_ap", "signal_lw_ts"):
                item.pop(k, None)
            pool_dirty = True
        hold_cost = v98.to_float(item.get("hold_cost"), 0.0)
        hold_cost_val = round(hold_cost, 3) if hold_cost > 0 else None
        hold_dd_val = None
        hold_peak_val = None
        _raw_half = v98.to_float(item.get("hold_half_sell_px"), 0.0)
        hold_half_val = round(_raw_half, 3) if _raw_half > 0 else None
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
        is_smart = (item.get("source") == "smart") or (item.get("group") == "一键智选")
        is_manual = (item.get("source") == "manual") or is_smart or is_holding
        row_source_val = "smart" if is_smart else ("manual" if is_manual else "auto")
        lw_mp, lw_ap, lw_ts = prev_lw.get(code, (None, None, ""))
        if lw_mp is not None or lw_ap is not None:
            lw_kept += 1
        mp_w = parse_lw_to_wan(lw_mp)
        ap_w = parse_lw_to_wan(lw_ap)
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
            pos_pct = int(res.get("pos_pct") or 0)
            blocked_reason = res.get("blocked_reason", "")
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
            dip_px = float(z_obj.get("dip_px") or round(sig_c * 0.985, 2))
            z_obj["dip_px"] = dip_px
            trig_px = float(res.get("trigger_price") or z_obj.get("trigger_price") or 0.0)
            box_floor = float(res.get("box_floor") or z_obj.get("box_floor") or 0.0)
            cur_px = float(res.get("close") or 0.0)
            sig, sig_tip, lw_keep, final_pos = calc_v14_signal_py(
                pt, focus_sc, mp_w, ap_w, raw_amt_wan, has_risk, is_manual, is_holding,
                sh_bull20, market_breadth, dip_px, hit_word, is_quasi=is_quasi_dragon,
                vwap_hold=vwap_hold, time_phase=r_phase, is_t1_watch=is_t1_watch,
                trig_px=trig_px, box_floor=box_floor, cur_px=cur_px, is_loss=is_loss,
            )
            base_rank_sc = 0 if pt == "COIL_PREP" else v98.calc_final_rank_score(focus_sc, mp_w, ap_w, raw_amt_wan, pool_type=pt)
            hub_delta, is_hot_nuke = calc_hub_delta_py(
                code, real_ind if is_valid_industry_py(real_ind) else "", prev_lw_hub,
                gain60=res.get("gain60"), pos_250=res.get("pos_250"), pct=res.get("pct"),
            )
            rank_sc = 0 if pt == "COIL_PREP" else int(min(max(base_rank_sc + hub_delta, 0), 100))
            prev_close_val = round(float(rt["prev_close"]), 2) if (rt and rt.get("prev_close")) else None
            prev_is_zt_val = False
            board_cnt_val = 0
            vol_ratio5_val = res.get("vol_ratio5")
            _ch_ohlc = (res.get("chart") or {}).get("ohlc") if isinstance(res.get("chart"), dict) else None
            if isinstance(_ch_ohlc, list) and len(_ch_ohlc) >= 3:
                _y_c, _y_hi, _p2_c = float(_ch_ohlc[-2][1] or 0), float(_ch_ohlc[-2][3] or 0), float(_ch_ohlc[-3][1] or 0)
                if _p2_c > 0 and _y_c > 0 and ((_y_c - _p2_c) / _p2_c) >= 0.095 and abs(_y_c - _y_hi) <= max(0.015, _y_c * 0.002):
                    prev_is_zt_val = True
                for _bk in range(len(_ch_ohlc) - 1, 0, -1):
                    _c_cur, _h_cur, _c_prv = float(_ch_ohlc[_bk][1] or 0), float(_ch_ohlc[_bk][3] or 0), float(_ch_ohlc[_bk - 1][1] or 0)
                    if _c_prv > 0 and _c_cur > 0 and ((_c_cur - _c_prv) / _c_prv) >= 0.095 and abs(_c_cur - _h_cur) <= max(0.015, _c_cur * 0.002):
                        board_cnt_val += 1
                    else:
                        break
            hold_td_val = count_trade_days_between(hold_date_val, trade_date, idx_map) if (is_holding and hold_date_val) else 0
            rows.append({
                "code": code, "name": res["name"], "group": item.get("group", "观察"),
                "source": row_source_val, "real_industry": real_ind,
                "hold_cost": hold_cost_val, "hold_peak": hold_peak_val, "hold_dd_pct": hold_dd_val, "hold_half_sell_px": hold_half_val, "hold_date": hold_date_val, "hold_time": str(item.get("hold_time") or ""), "hold_trade_days": hold_td_val, "board_cnt": board_cnt_val, "vol_ratio5": vol_ratio5_val,
                "added_date": item.get("added_date", trade_date), "tech_date": r_tech_date, "tech_ts": r_tech_ts, "tech_close": r_tech_close,
                "is_t1_dip_watch": is_t1_watch, "signal_date": res.get("signal_date") or item.get("signal_date") or "",
                "signal_close": res.get("signal_close") or item.get("signal_close"),
                "signal_stop": res.get("signal_stop") or item.get("signal_stop"), "signal_rank_score": item.get("signal_rank_score"), "signal_lw_mp": item.get("signal_lw_mp"), "signal_lw_ap": item.get("signal_lw_ap"), "health_score": health_sc,
                "trigger_price": trig_px if trig_px > 0 else None, "box_floor": box_floor if box_floor > 0 else None,
                "day_open": day_open_val, "day_high": day_high_val, "day_low": day_low_val, "hit_times": int(item.get("hit_times", 1)),
                "pool_type": pt, "matched_engines": res.get("matched_engines") or ([pt] if pt != "DIAG" else []),
                "engine_scores": res.get("engine_scores") or {}, "v98_tag": res.get("v98_tag", ""),
                "hit_cnt": hit_cnt, "hit_word": hit_word, "hit_summary": res.get("hit_summary", ""), "hit_charts": res.get("hit_charts", "单票全检"),
                "hy_name": res.get("hy_name", "精准宽基"), "peer_name": res.get("peer_name", res.get("hy_name", "精准宽基")),
                "hy_ok": bool(res.get("hy_ok", False)), "hy_is_proxy": False,
                "is_zt": bool(res.get("is_zt", False)), "prev_is_zt": prev_is_zt_val, "prev_close": prev_close_val, "is_quasi_dragon": is_quasi_dragon, "is_loss": is_loss,
                "is_low_val": bool(res.get("is_low_val", False)), "pe_ttm": res.get("pe_ttm"), "pb": res.get("pb"),
                "safety_grade": res.get("safety_grade", "中安全垫"), "lifecycle_stage": res.get("lifecycle_stage", ""),
                "data_src": res.get("data_src", data_src_label),
                "time_phase": r_phase, "vol_ratio": r_ratio, "vwap": res.get("vwap"), "live_vwap": res.get("vwap"), "vwap_hold": vwap_hold,
                "need_calc": False, "focus_score": focus_sc, "v156_score": res.get("v156_score") or 0.0, "min_tech_score": int(res.get("min_tech_score") or V14_MIN_TECH_SCORE),
                "min_total_score": int(V14_MIN_TOTAL_SCORE.get(pt, 60)),
                "rank_score": rank_sc, "hub_nuke": is_hot_nuke, "buy_rank": 0, "dragon_rank": 0,
                "mv": res.get("mv"), "price": cur_px, "change_pct": res.get("pct"), "hsl": res.get("turn"),
                "raw_amt_wan": raw_amt_wan, "amt_wan": raw_amt_wan, "winner": res.get("winner"), "scr": res.get("scr"),
                "bot_support": res.get("bot_support"), "lights": lights, "rr": res.get("rr"),
                "hard_res": res.get("hard_res", z_obj.get("hard_res")), "res_is_hard": bool(res.get("res_is_hard", z_obj.get("res_is_hard", False))),
                "hard_dist_pct": res.get("hard_dist_pct", z_obj.get("hard_dist_pct")), "alpha_id": res.get("alpha_id"),
                "down_res": res.get("down_res"), "beta20": res.get("beta20"), "down_beta20": res.get("down_beta20"),
                "pos_250": res.get("pos_250"), "ma_glue": res.get("ma_glue"), "cost_ratio": res.get("cost_ratio"),
                "box_amp20": res.get("box_amp20"), "box_pos20": res.get("box_pos20"),
                "vcr": res.get("vcr"), "er10": res.get("er10"), "vcp_coil": bool(res.get("vcp_coil", False)),
                "vcp_tight": bool(res.get("vcp_tight", False)), "vol_dry": bool(res.get("vol_dry", False)),
                "alpha_hy": res.get("alpha_hy"), "rs_pan": res.get("rs_pan"), "rs_hy": res.get("rs_hy"), "gain60": res.get("gain60"),
                "status_code": sc, "pos_pct": pos_pct, "final_pos": final_pos, "zones": z_obj,
                "why_pick": res.get("why_pick", ""), "core_risk": res.get("core_risk", ""),
                "price_xi": dip_px, "price_bo": res.get("price_bo"), "price_sell": res.get("price_sell"), "price_stop": res.get("price_stop"),
                "today_res": res.get("today_res"), "tom_def": res.get("tom_def"), "def_label": res.get("def_label", "卖10防针损"),
                "tom_res": res.get("tom_res"), "tom_res_name": res.get("tom_res_name", "压"),
                "c1_cmd": res.get("c1_cmd", "-"), "c2_top": res.get("c2_top", "-"), "c2_bot": res.get("c2_bot", "-"),
                "c3_top": res.get("c3_top", "-"), "c3_bot": res.get("c3_bot", "-"), "c4_top": res.get("c4_top", "-"), "c4_bot": res.get("c4_bot", "-"),
                "has_fatal_risk": has_risk, "bad_red_tags": res.get("bad_red_tags") or [], "bad_red_reasons": res.get("bad_red_reasons") or [], "bad_yellow_tags": res.get("bad_yellow_tags") or [], "blocked_reason": blocked_reason,
                "lw_mingpan": lw_mp, "lw_anpan": lw_ap, "lw_total": (round(float(mp_w or 0.0) + float(ap_w or 0.0), 2) if (mp_w is not None or ap_w is not None) else None), "lw_ts": lw_ts,
                "signal": sig, "signal_tip": sig_tip, "lw_keep": lw_keep,
            })
        else:
            chg = ((rt["close"] - rt["prev_close"]) / rt["prev_close"] * 100.0) if rt["prev_close"] > 0 else 0.0
            fb_sig = ("💼 持仓守护·数据不足" if is_holding else "📌 自选保留·数据不足") if is_manual else "❌ 踢出·非双梯队"
            fb_tip = "持仓/自选不自动踢｜K线不足60日或非主板" if is_manual else "K线不足60日或非主板"
            raw_amt = round(rt["amount"] / 10000.0, 1)
            cp = round(rt["close"], 2)
            dip_px = round(cp * 0.985, 2)
            rows.append({
                "code": code, "name": rt["name"] or item.get("name", code), "group": item.get("group", "观察"),
                "source": row_source_val, "real_industry": real_ind,
                "hold_cost": hold_cost_val, "hold_peak": hold_peak_val, "hold_dd_pct": hold_dd_val, "hold_half_sell_px": hold_half_val, "hold_date": hold_date_val,
                "added_date": item.get("added_date", trade_date), "tech_date": trade_date, "tech_ts": now_full_ts, "tech_close": cp,
                "is_t1_dip_watch": False, "signal_date": "", "signal_close": None, "signal_stop": None,
                "trigger_price": None, "box_floor": None,
                "day_open": day_open_val, "day_high": day_high_val, "day_low": day_low_val, "hit_times": int(item.get("hit_times", 1)),
                "pool_type": "DIAG", "matched_engines": [], "engine_scores": {}, "v98_tag": "次新/非主板",
                "hit_cnt": 0, "hit_word": "", "hit_summary": "数据不足 · 0灯", "hit_charts": "基础行情", "hy_name": "缺失", "peer_name": "缺失", "hy_ok": False, "hy_is_proxy": False,
                "is_zt": False, "is_quasi_dragon": False, "is_loss": bool(rt.get("is_loss", False)), "is_low_val": bool(rt.get("is_low_val", False)),
                "pe_ttm": rt.get("pe_ttm"), "pb": rt.get("pb"), "safety_grade": "待评估", "lifecycle_stage": "",
                "data_src": "基础快照", "time_phase": time_phase, "vol_ratio": vol_ratio, "vwap": cp, "live_vwap": cp, "vwap_hold": True,
                "need_calc": False, "focus_score": 0, "v156_score": 0.0, "min_tech_score": 0, "min_total_score": 0, "rank_score": 0, "hub_nuke": False,
                "buy_rank": 0, "dragon_rank": 0, "mv": round(rt["float_mv"], 0), "price": cp,
                "change_pct": round(chg, 2), "hsl": round(rt["turnover"], 1), "raw_amt_wan": raw_amt, "amt_wan": raw_amt,
                "winner": None, "scr": None, "bot_support": None, "lights": 0, "rr": None, "hard_res": None, "res_is_hard": False, "hard_dist_pct": 99.0,
                "alpha_id": None, "down_res": None, "beta20": None, "down_beta20": None, "pos_250": None, "ma_glue": None, "cost_ratio": None, "box_amp20": None, "box_pos20": None, "vcr": None, "er10": None, "vcp_coil": False, "vcp_tight": False, "vol_dry": False,
                "alpha_hy": None, "rs_pan": None, "rs_hy": None, "gain60": None, "status_code": 0, "pos_pct": 0, "final_pos": 0,
                "zones": {"dip_px": dip_px, "stop_line": round(cp * 0.955, 2), "buy_lo": round(cp * 0.978, 2), "buy_hi": round(cp * 0.992, 2), "sell_lo": round(cp * 1.030, 2), "sell_hi": round(cp * 1.06, 2)},
                "why_pick": "基础行情快照（K线不足60日或非主板）", "core_risk": "历史数据不足，不参与V15.7模型评估",
                "price_xi": dip_px, "price_bo": round(cp * 1.03, 2), "price_sell": round(cp * 1.06, 2), "price_stop": round(cp * 0.955, 2),
                "today_res": round(cp * 1.03, 2), "tom_def": round(cp * 0.955, 2), "def_label": "卖10防针损", "tom_res": round(cp * 1.03, 2), "tom_res_name": "压",
                "c1_cmd": "K线不足60日或非主板", "c2_top": "-", "c2_bot": "-", "c3_top": "-", "c3_bot": "-", "c4_top": "数据不足", "c4_bot": "-",
                "has_fatal_risk": False, "bad_red_tags": [], "bad_yellow_tags": [], "blocked_reason": "K线不足60日或非主板",
                "lw_mingpan": lw_mp, "lw_anpan": lw_ap, "lw_total": (round(float(mp_w or 0.0) + float(ap_w or 0.0), 2) if (mp_w is not None or ap_w is not None) else None), "lw_ts": lw_ts, "signal": fb_sig, "signal_tip": fb_tip, "lw_keep": is_manual,
            })
    # 已按用户要求彻底关闭自动删除：所有选出股票均保留在池内（未通过终审者归入「⚠️ 淘汰待删」由用户手动删除）
    if pool_dirty:
        save_pool(pool)
    # 同步刷新独立持仓保险箱 holdings.json 中的最新最高价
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
    eng_bonus_map = {"LOW_QI": 12, "DI_TO_QI": 10, "KW_RES": 9, "BOX_BREAK": 6, "DRAGON": 4, "COIL_PREP": 0}
    rows.sort(
        key=lambda r: (
            tier_group_py(r),
            (r.get("rank_score") or 0) + float(r.get("v156_score") or 0.0) * 0.25 + eng_bonus_map.get(r.get("pool_type"), 0),
            int(r.get("focus_score") or 0),
        ),
        reverse=True,
    )
    is_diverge_py = bool(isinstance(market_breadth, dict) and market_breadth.get("is_diverge"))
    b_rank, d_rank = 1, 1
    for r in rows:
        pt = r.get("pool_type")
        if pt == "COIL_PREP":
            continue
        lw_ts_r = str(r.get("lw_ts") or "").strip()
        if is_live_intraday:
            lw_age = v98.calc_trading_minutes_between(lw_ts_r, now_bj=now_bj) if lw_ts_r else None
            lw_exp = bool(lw_age is not None and (lw_age >= 9999 or lw_age >= v98.LW_EXPIRE_TRADE_MINS))
        else:
            lw_exp = bool(lw_ts_r and lw_ts_r[:10] < trade_date)
        hsl_v = v98.to_float(r.get("hsl"), 0.0)
        rr_v = v98.to_float(r.get("rr"), 0.0)
        has_lw = (r.get("lw_mingpan") not in (None, "")) or (r.get("lw_anpan") not in (None, ""))
        is_slow_t1 = (pt not in ("BOX_BREAK", "DRAGON")) and (0 < hsl_v < 1.2)
        is_weak_mom = (pt not in ("BOX_BREAK", "DRAGON")) and (rr_v >= 1.20)
        sc_floor = 54 if (pt in V14_TIER1_POOLS and not has_lw) else v98.FEATURED_MIN_SCORE
        v156_ok = (not r.get("v156_score")) or (float(r.get("v156_score") or 0.0) >= 66.0)
        feat_ok = (
            is_buyable_action(r)
            and sh_bull20
            and (not is_diverge_py)
            and (int(r.get("focus_score") or 0) >= V14_MIN_TECH_SCORE)
            and v156_ok
            and (not is_weak_mom)
            and (not is_slow_t1)
            and (int(r.get("rank_score") or 0) >= sc_floor)
            and (not r.get("is_loss"))
            and (not lw_exp)
            and (not r.get("hub_nuke"))
        )
        if not feat_ok:
            continue
        if pt == "DRAGON":
            if d_rank <= 2:
                r["dragon_rank"] = d_rank
                d_rank += 1
        elif b_rank <= 3:
            r["buy_rank"] = b_rank
            b_rank += 1
    # 为缺少简介/概念的池内股票补拉 F10 资料（已拉过则直接复用 prev_prof_map，耗时 0 秒）
    miss_prof_codes = []
    for r in rows:
        c = str(r.get("code") or "").strip()
        if not r.get("profile") and c in prev_prof_map:
            r["profile"] = prev_prof_map[c]
            if not r.get("real_industry") and prev_prof_map[c].get("ind"):
                r["real_industry"] = prev_prof_map[c]["ind"]
        if not r.get("profile"):
            miss_prof_codes.append((c, str(r.get("real_industry") or "")))
    if miss_prof_codes:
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
                if not r.get("real_industry") and fetched_profs[c].get("ind"):
                    r["real_industry"] = fetched_profs[c]["ind"]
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
        "env": env_txt,
        "market_breadth": market_breadth,
        "breadth_history": br_hist,
        "data_src": data_src_label,
        "hy_cover": f"{peer_ok_cnt}/{len(rows)}",
        "lw_status": f"老王 {lw_kept}/{len(rows)}" if lw_kept > 0 else "待抓老王",
        "last_ocr_codes": last_ocr_codes,
        "rows": rows,
    }
    render_outputs(state_obj, charts_map)
if __name__ == "__main__":
    main()
