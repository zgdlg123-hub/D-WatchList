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
  <title>V11.6 四核超短 + 满血中枢 + 竞价 + 公告扫雷 · 驾驶舱</title>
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

    /* 四层全链路数据时效雷达（点击即刷新） */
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
    .breadth-bar.diverge { background: #fef2f2; border-color: #ef4444; color: #991b1b; border-width: 2px; }
    .breadth-bar.freeze { background: #eff6ff; border-color: #2563eb; color: #1e3a8a; border-width: 2px; }


    /* V11.6 老王行情中枢总闸面板（宏观 + 涨停情绪梯队 + 美股强映射 + 主线前8/失血倒5 + 东财热榜） */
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

    /* V11.5 9:25 集合竞价一锤定音面板 */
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

    /* 四核独立标签栏 */
    .view-tabs { display: flex; gap: 6px; margin-bottom: 10px; flex-wrap: wrap; }
    .vtab { border: 1px solid #cbd5e1; background: #f8fafc; color: #475569; border-radius: 999px; padding: 6px 11px; font-size: 12px; font-weight: 600; cursor: pointer; }
    .vtab.active { background: #0f172a; color: #ffd60a; border-color: #0f172a; }
    .vtab-gold { border-color: #eab308; background: #fefce8; color: #854d0e; }
    .vtab-gold.active { background: #854d0e; color: #fef08a; border-color: #854d0e; }
    .vtab-hold { border-color: #0284c7; background: #f0f9ff; color: #0369a1; }
    .vtab-hold.active { background: #0369a1; color: #fff; border-color: #0369a1; }
    .vtab-dragon { border-color: #f43f5e; background: #fff1f2; color: #be123c; }
    .vtab-dragon.active { background: #e11d48; color: #fff; border-color: #e11d48; }
    .vtab-kw { border-color: #8b5cf6; background: #f5f3ff; color: #6d28d9; }
    .vtab-kw.active { background: #7c3aed; color: #fff; border-color: #7c3aed; }
    .vtab-trend { border-color: #16a34a; background: #f0fdf4; color: #166534; }
    .vtab-trend.active { background: #15803d; color: #fff; border-color: #15803d; }
    .vtab-tswing { border-color: #0891b2; background: #ecfeff; color: #155e75; }
    .vtab-tswing.active { background: #0e7490; color: #fff; border-color: #0e7490; }

    /* 主列表表格 */
    .table-box { overflow-x: auto; -webkit-overflow-scrolling: touch; border: 1px solid #e2e8f0; border-radius: 10px; }
    table { width: 100%; border-collapse: collapse; min-width: 1480px; font-size: 12.5px; }
    th, td { padding: 8px 7px; text-align: center; border-bottom: 1px solid #eef0f3; white-space: nowrap; }
    th { background: #f1f5f9; font-weight: 600; color: #334155; position: sticky; top: 0; }
    th.col-lw { background: #eef2ff; color: #3730a3; }
    th.col-v98 { background: #fdf4ff; color: #7e22ce; }
    th.col-buy { background: #ecfdf5; color: #166534; }
    th.col-sell { background: #fff7ed; color: #9a3412; }
    td:first-child, th:first-child { position: sticky; left: 0; z-index: 1; text-align: left; padding-left: 10px; }
    th:first-child { background: #f1f5f9; z-index: 2; }
    .stk-cell { display: flex; align-items: center; gap: 7px; }
    .stk-chk { width: 16px; height: 16px; margin: 0; accent-color: #dc2626; cursor: pointer; flex-shrink: 0; }
    .stk-link { cursor: pointer; }
    .top-pill { display: inline-block; font-size: 10px; font-weight: 800; padding: 1px 5px; border-radius: 4px; background: #fef08a; color: #854d0e; border: 1px solid #eab308; margin-left: 4px; vertical-align: middle; }
    .dragon-pill { display: inline-block; font-size: 10px; font-weight: 800; padding: 1px 5px; border-radius: 4px; background: #ffe4e6; color: #be123c; border: 1px solid #fb7185; margin-left: 4px; vertical-align: middle; }
    .safe-pill { display: inline-block; font-size: 10px; font-weight: 800; padding: 1px 5px; border-radius: 4px; background: #dcfce7; color: #166534; border: 1px solid #86efac; margin-left: 4px; vertical-align: middle; }
    .safe-pill.mid { background: #e0f2fe; color: #075985; border-color: #7dd3fc; }
    .safe-pill.thin { background: #fef3c7; color: #92400e; border-color: #fcd34d; }
    .hold-pill { display: inline-block; font-size: 10px; font-weight: 800; padding: 1px 5px; border-radius: 4px; background: #dbeafe; color: #1d4ed8; border: 1px solid #60a5fa; margin-left: 4px; vertical-align: middle; }
    .hold-pill.danger { background: #fee2e2; color: #b91c1c; border-color: #ef4444; }
    .hold-pill.profit { background: #fef9c3; color: #854d0e; border-color: #eab308; }
    .loss-pill { display: inline-block; font-size: 10px; font-weight: 800; padding: 1px 4px; border-radius: 4px; background: #fef2f2; color: #b91c1c; border: 1px solid #fca5a5; margin-left: 3px; vertical-align: middle; }

    /* 主线顺风 / 板块失血 / 热榜 / 美股 / 公告雷 徽章 */
    .hub-pill { display: inline-block; font-size: 10px; font-weight: 800; padding: 1px 5px; border-radius: 4px; margin-left: 3px; vertical-align: middle; }
    .hub-pill.wind { background: #dcfce7; color: #15803d; border: 1px solid #4ade80; }
    .hub-pill.bleed { background: #fee2e2; color: #b91c1c; border: 1px solid #f87171; }
    .hub-pill.hot-up { background: #fef3c7; color: #92400e; border: 1px solid #f59e0b; }
    .hub-pill.hot-over { background: #ffedd5; color: #9a3412; border: 1px solid #fb923c; }
    .hub-pill.hot-nuke { background: #fecaca; color: #7f1d1d; border: 1px solid #dc2626; }
    .hub-pill.us-up { background: #e0f2fe; color: #0369a1; border: 1px solid #38bdf8; }
    .hub-pill.us-dn { background: #fee2e2; color: #991b1b; border: 1px solid #ef4444; }
    .hub-pill.ann-mine { background: #7f1d1d; color: #fef08a; border: 1px solid #dc2626; }

    .eng-mini { display: inline-block; font-size: 10px; font-weight: 700; padding: 1px 5px; border-radius: 4px; margin-right: 3px; border: 1px solid #cbd5e1; background: #f8fafc; color: #334155; }
    .eng-mini.dragon { background: #ffe4e6; color: #be123c; border-color: #fda4af; }
    .eng-mini.kw { background: #f3e8ff; color: #6d28d9; border-color: #d8b4fe; }
    .eng-mini.sb { background: #dcfce7; color: #166534; border-color: #86efac; }
    .eng-mini.ts { background: #cffafe; color: #155e75; border-color: #67e8f9; }

    /* 四色区间单元格样式 */
    .z-pill { display: inline-block; padding: 2px 6px; border-radius: 5px; font-size: 11.5px; font-weight: 700; }
    .z-buy { background: #dcfce7; color: #166534; border: 1px solid #86efac; }
    .z-sell { background: #ffedd5; color: #9a3412; border: 1px solid #fdba74; }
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
    tr.row-dragon td { background: #fff1f2; }
    tr.row-green td { background: #e8f8ec; }
    tr.row-tswing td { background: #ecfeff; }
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

    /* 二级功能弹窗 */
    .modal-bg { display: none; position: fixed; inset: 0; background: rgba(15,23,42,0.65); z-index: 160; align-items: center; justify-content: center; padding: 12px; }
    .modal-bg.show { display: flex; }
    .modal { background: #fff; border-radius: 14px; padding: 16px; width: 100%; max-width: 460px; box-shadow: 0 12px 32px rgba(0,0,0,0.30); max-height: 92vh; overflow-y: auto; }
    .modal h3 { margin: 0 0 8px 0; font-size: 16px; }
    .modal p { margin: 0 0 10px 0; font-size: 12px; color: #64748b; line-height: 1.5; }
    .modal label.fld-lbl { display: block; font-size: 12px; font-weight: 700; color: #334155; margin-bottom: 4px; }
    .modal textarea, .modal input[type="text"], .modal input[type="number"], .modal input[type="password"] { width: 100%; padding: 9px 10px; border: 1px solid #cbd5e1; border-radius: 8px; font-size: 14px; margin-bottom: 10px; }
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
    .hero-tswing { background: linear-gradient(135deg, rgba(8,145,178,0.28), rgba(15,23,42,0.92)); border-color: rgba(56,189,248,0.5); }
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

    .ruler-card { background: #0f1624; border: 1px solid #1e293b; border-radius: 13px; padding: 12px 13px; margin-bottom: 10px; }
    .ruler-hd { display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px; font-size: 12.5px; font-weight: 800; color: #f8fafc; gap: 6px; flex-wrap: wrap; }
    .ruler-stage { font-size: 11px; font-weight: 700; padding: 2px 8px; border-radius: 999px; background: #1e293b; color: #38bdf8; }
    .ruler-wrap { position: relative; padding: 24px 4px 10px 4px; }
    .ruler-track { position: relative; height: 12px; border-radius: 999px; background: #1e293b; overflow: visible; }
    .ruler-seg { position: absolute; top: 0; height: 12px; }
    .ruler-tick { position: absolute; top: -4px; width: 2px; height: 20px; background: rgba(226,232,240,0.5); transform: translateX(-50%); }
    .ruler-dot { position: absolute; top: 50%; width: 17px; height: 17px; border-radius: 50%; background: #fff; border: 3px solid #facc15; box-shadow: 0 0 12px rgba(250,204,21,0.9); transform: translate(-50%, -50%); z-index: 4; }
    .ruler-dot-lbl { position: absolute; top: -25px; transform: translateX(-50%); font-size: 11px; font-weight: 800; color: #0f172a; background: #facc15; padding: 1px 6px; border-radius: 5px; white-space: nowrap; z-index: 5; }
    .ruler-labels { display: grid; grid-template-columns: repeat(4, 1fr); gap: 6px; margin-top: 10px; }
    @media (max-width: 560px) { .ruler-labels { grid-template-columns: repeat(2, 1fr); } }
    .rl-item { background: #141d2e; border: 1px solid #1f2b42; border-radius: 8px; padding: 7px 6px; text-align: center; }
    .rl-item.active-zone { border-color: #facc15; box-shadow: 0 0 0 1px rgba(250,204,21,0.5); background: #192438; }
    .rl-item .k { font-size: 10.5px; color: #94a3b8; font-weight: 700; }
    .rl-item .v { font-size: 12.8px; font-weight: 800; margin-top: 2px; }
    .rl-item .d { font-size: 10.5px; margin-top: 2px; font-weight: 600; color: #cbd5e1; }
    .ruler-kpi { display: grid; grid-template-columns: repeat(3, 1fr); gap: 6px; margin-top: 8px; padding-top: 8px; border-top: 1px dashed #24324a; }
    .rk-pill { background: #0b111e; border: 1px solid #1e293b; border-radius: 8px; padding: 6px; text-align: center; }
    .rk-pill .k { font-size: 10.5px; color: #94a3b8; }
    .rk-pill .v { font-size: 12.5px; font-weight: 800; margin-top: 2px; }

    .manual-card { background: #0f1624; border: 1px solid #26344d; border-radius: 13px; padding: 12px 13px; margin-bottom: 10px; }
    .manual-hd { display: flex; justify-content: space-between; align-items: center; gap: 6px; margin-bottom: 9px; font-size: 13px; font-weight: 800; color: #facc15; flex-wrap: wrap; }
    .manual-grid { display: grid; grid-template-columns: repeat(2, 1fr); gap: 8px; }
    @media (max-width: 600px) { .manual-grid { grid-template-columns: 1fr; } }
    .m-sec { background: #141d2e; border: 1px solid #1f2b42; border-radius: 9px; padding: 9px 10px; font-size: 12.2px; line-height: 1.6; color: #e2e8f0; }
    .m-sec.sec-buy { border-left: 3px solid #22c55e; }
    .m-sec.sec-sell { border-left: 3px solid #f97316; }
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
        <h1>📋 V12.0 狙击手双核 + 分化空仓 + 55分批 + 公告扫雷</h1>

        <div class="meta" id="metaLine">更新：-- ｜ 现价刷新：--</div>
      </div>
      <div class="meta" id="livePill" style="cursor:pointer;padding:4px 9px;background:#ecfdf5;color:#059669;border-radius:999px;font-weight:600;" onclick="toggleAutoLive()">🟢 现价15秒自动刷新</div>
    </div>

    <!-- 四层全链路数据时效雷达 -->
    <div class="fresh-bar">
      <button class="fr-chip ok" id="frQuoteBtn" onclick="refreshLiveQuotes(true)">
        <span id="frQuoteTxt">🟢 现价 等待刷新</span>
        <span class="fr-act">点我强刷</span>
      </button>
      <button class="fr-chip" id="frScanBtn" onclick="openScreenModal()">
        <span id="frScanTxt">🟣 全扫 --</span>
        <span class="fr-act">点我重扫</span>
      </button>
      <button class="fr-chip" id="frTechBtn" onclick="triggerCloudWatch('watch_only', '正在用 V11.6 四核引擎重算监控池四图与四色区间...')">
        <span id="frTechTxt">☁️ 四图 --</span>
        <span class="fr-act">点我重算</span>
      </button>
      <button class="fr-chip" id="frLwBtn" onclick="goFetchPendingLaowang()">
        <span id="frLwTxt">⚡ 老王 待检</span>
        <span class="fr-act">一键复验</span>
      </button>
    </div>

    <!-- 全主板真实涨跌广度横幅 -->
    <div id="breadthBar" class="breadth-bar"></div>

    <!-- V11.6 老王行情中枢总闸（宏观 + 涨停情绪梯队 + 美股强映射 + 主线/失血 + 热榜） -->
    <div id="hubBar" class="hub-bar"></div>

    <!-- V11.5 9:25 集合竞价一锤定音面板 -->
    <div id="auctionBar" class="auction-bar"></div>

    <!-- 快捷操作栏 -->
    <div class="toolbar">
      <button class="btn btn-purple" id="btnScreen" onclick="openScreenModal()">🎯 全天候选股</button>
      <button class="btn btn-teal" onclick="goFetchLaowang()">⚡ 全部去老王验资</button>
      <button class="btn btn-amber" onclick="toggleAuctionPanel()">🔔 9:25竞价</button>
      <button class="btn btn-green" id="btnLocalRefresh" onclick="refreshLocalFourCharts()">🔄 刷新四图(免遥控)</button>
      <button class="btn btn-primary" onclick="openAddModal()">➕ 批量加股</button>
      <button class="btn btn-red" id="btnBatchDel" onclick="openBatchDeleteModal()">🗑️ 批量删除</button>
      <button class="btn btn-amber" onclick="triggerFilePick()">📷 截图识股</button>
      <button class="btn btn-gray" id="btnRefreshFund" onclick="triggerCloudWatch('watch_only', '正在用 V11.6 四核引擎重算监控池四图...')">☁️ 云端重算</button>
      <button class="btn btn-gray" onclick="openImportModal()">📋 手动粘贴</button>
      <a class="btn btn-dark" href="./backtest.html">🔬 V13赛马</a>
<a class="btn btn-amber" href="./forward.html">📊 前向追踪池</a>
      <button class="btn btn-gray" id="btnBind" onclick="openPatModal()">⚙️ 绑定遥控器</button>
      <input type="file" id="ocrFileInput" accept="image/*" style="display:none" onchange="handleOcrFile(event)">
    </div>

    <div id="statusBar" class="status-bar"></div>
    <div id="holdAlarmBar" class="hold-alarm"></div>

    <!-- 顶部 4 筛选卡片（淘汰票自动静默删除，口径严丝合缝） -->
    <div class="cards">
      <div class="card card-buy" id="cardBuy" onclick="setViewTab('buy')">
        <div class="lbl">现价可买/龙头/反包</div>
        <div class="num c-green" id="cntBuy">0</div>
        <div class="hint">实时风控+赔率合格</div>
      </div>
      <div class="card card-wait" id="cardWait" onclick="setViewTab('wait')">
        <div class="lbl">偏高/潜伏/观察</div>
        <div class="num c-blue" id="cntWait">0</div>
        <div class="hint">含等绿区/大底/自选/待验</div>
      </div>
      <div class="card card-kick" id="cardKick" onclick="setViewTab('kick')">
        <div class="lbl">待清/风控拦截</div>
        <div class="num c-red" id="cntKick">0</div>
        <div class="hint">验资后自动静默清理</div>
      </div>
      <div class="card card-all" id="cardAll" onclick="setViewTab('all')">
        <div class="lbl">监控总池</div>
        <div class="num" id="cntTotal">0</div>
        <div class="hint">点击看全部</div>
      </div>
    </div>

    <!-- 四核独立标签栏 -->
    <div class="view-tabs">
      <button class="vtab vtab-gold" id="tabFocus" onclick="setViewTab('focus')">🏆 今日精选(≥66非亏) (<span id="tCntFocus">0</span>)</button>
      <button class="vtab vtab-hold" id="tabHold" onclick="setViewTab('hold')">💼 我的持仓 (<span id="tCntHold">0</span>)</button>
      <button class="vtab" id="tabStrict" onclick="setViewTab('strict')">✅ 全部留池 (<span id="tCntStrict">0</span>)</button>
      <button class="vtab vtab-kw" id="tabKw" onclick="setViewTab('kw')">⚡ 关键词共振(主力) (<span id="tCntKw">0</span>)</button>
      <button class="vtab vtab-dragon" id="tabDragon" onclick="setViewTab('dragon')">🚀 低位龙头(主力) (<span id="tCntDragon">0</span>)</button>
      <button class="vtab vtab-tswing" id="tabTswing" onclick="setViewTab('tswing')">🔄 T+1强势反包 (<span id="tCntTswing">0</span>)</button>
      <button class="vtab vtab-trend" id="tabTrend" onclick="setViewTab('trend')">📈 稳健慢牛(3-5日) (<span id="tCntTrend">0</span>)</button>
      <button class="vtab" id="tabSeed" onclick="setViewTab('seed')">🟡 圆弧大底(3-5日) (<span id="tCntSeed">0</span>)</button>
      <button class="vtab" id="tabManual" onclick="setViewTab('manual')">📌 手动自选 (<span id="tCntManual">0</span>)</button>
      <button class="vtab" id="tabAll" onclick="setViewTab('all')">📋 全部 (<span id="tCntAll">0</span>)</button>
    </div>

    <div class="table-box">
      <table>
        <thead>
          <tr>
            <th>
              <div class="stk-cell">
                <input type="checkbox" class="stk-chk" id="chkAll" onchange="toggleSelectAll(this.checked)">
                <span>股票（点名称看T+1说明书 · 主线/失血/热榜/美股/公告雷）</span>
              </div>
            </th>
            <th>总分 / 门槛</th>
            <th class="col-v98">独立引擎 / 真实行业</th>
            <th>现价 / 涨幅</th>
            <th>换手 / T+1赔率</th>
            <th class="col-lw">老王明盘</th>
            <th class="col-lw">老王暗盘 / 时效</th>
            <th>15秒实时裁决 / 持仓四态</th>
            <th class="col-v98">📍 现价落点 &amp; 专属指标</th>
            <th class="col-buy">🟢 T日绿买区间</th>
            <th class="col-sell">🟠 次日橙卖 / 🔴 止损</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody id="tbody"></tbody>
      </table>
    </div>
    <div class="foot">
      V11.6 零噪音满血版（老王涨停情绪梯队 + 美股强映射 + 9:25竞价决策 + 近15天公告自动扫雷 + 淘汰票自动静默删除）；钉钉仅由 hold_monitor.py 为持仓报警。
    </div>
  </div>

  <!-- 黑曜石 3 秒交易驾驶舱弹窗 -->
  <div class="chart-modal-bg" id="chartModal" onclick="if(event.target===this) closeChartModal()">
    <div class="chart-sheet" id="chartSheet"></div>
  </div>

  <!-- 持仓设置弹窗 -->
  <div class="modal-bg" id="holdModal">
    <div class="modal">
      <h3 id="holdModalTitle">💼 设置持仓成本与移动回撤线</h3>
      <p>保存后会同步到云端 <code>stock_pool.json</code>，后台 <b>hold_monitor.py</b> 会自动在盘中为你钉钉盯防，前端同步启动<b>持仓下跌四态诊断仪</b>。</p>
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
      <h3>📋 手动粘贴老王数据（自动写入当前时间戳并清理淘汰票）</h3>
      <p>如未自动跳回，可粘贴多行内容（每行：<code>代码,明盘,暗盘</code>）：</p>
      <textarea id="importText" rows="6" placeholder="粘贴多行 代码,明盘,暗盘 ..."></textarea>
      <div class="modal-actions">
        <button class="btn btn-gray" onclick="closeModal('importModal')">取消</button>
        <button class="btn btn-teal" onclick="applyBatchImport()">一键填入并终筛</button>
      </div>
    </div>
  </div>

  <!-- 跑 V11.6 四核独立选股弹窗 -->
  <div class="modal-bg" id="screenModal">
    <div class="modal">
      <h3>🎯 运行 V11.6 四核独立全主板选股（15~500 亿）</h3>
      <p>四套引擎各自独立选股、独立赋分；<b>老王终审未过线的自动选股将直接静默删除</b>，手动自选与持仓永久 0 分豁免保留：</p>
      <div class="eng-group-hd">一、V12.0 双核正期望主力开关（亏钱引擎已默认停用）</div>
      <label class="chk-row"><input type="checkbox" id="chkEngKw" checked> <b>⚡ 主力1·关键词共振</b>（次日短跑不恋战 · 仅放行技术分≥54）</label>
      <label class="chk-row chk-sub"><input type="checkbox" id="chk3Act" checked> ↳ 包含：3图同字共振（右侧突/攻/推/吸）</label>
      <label class="chk-row chk-sub"><input type="checkbox" id="chk2Act" checked> ↳ 包含：2图同字共振（含2日错峰补漏）</label>
      <label class="chk-row chk-sub"><input type="checkbox" id="chk3Di"> ↳ 3图圆弧大底（2年回测-0.22%·默认停用）</label>
      <label class="chk-row chk-sub"><input type="checkbox" id="chk2Di"> ↳ 2图圆弧大底（2年回测-0.22%·默认停用）</label>
      <label class="chk-row"><input type="checkbox" id="chkEngDragon" checked> <b>🚀 主力2·低位龙头</b>（V12.0第一印钞机 · 次日冲高51% · 冰点/主线走55分批格局）</label>
      <label class="chk-row"><input type="checkbox" id="chkEngTswing"> <b>🔄 强势反包</b>（2年回测-0.72%拖后腿·默认停用）</label>
      <label class="chk-row"><input type="checkbox" id="chkEngSlowBull"> <b>📈 稳健慢牛</b>（2年回测-0.29%·默认停用）</label>

      <div class="eng-group-hd">二、旧池清理选项</div>
      <label class="chk-row" style="border-bottom:none;color:#b45309;font-weight:600;">
        <input type="checkbox" id="chkClearOldAuto" checked> 选股前先清空旧的自动选股（保留手动自选与持仓）
      </label>
      <div class="modal-actions">
        <button class="btn btn-gray" onclick="closeModal('screenModal')">取消</button>
        <button class="btn btn-purple" onclick="submitRunScreener()">立即四核选股</button>
      </div>
    </div>
  </div>

  <!-- 批量加股弹窗 -->
  <div class="modal-bg" id="addModal">
    <div class="modal">
      <h3>➕ 批量新增手动自选股（永不自动踢）</h3>
      <p>可一次输入多只，用空格、逗号或换行隔开，默认归入手动自选并自动生成 T+1 四色区间：<br><b>贵州茅台 平安银行 000001</b></p>
      <textarea id="addInput" rows="4" placeholder="输入股票名称或6位代码..."></textarea>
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

<!-- === V11.6 第一段结束，紧接着下面粘贴第二段 === -->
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
const ANN_CACHE_KEY = "DWL_ANN_MINE_V1";
const HOLD_CACHE_KEY = "DWL_HOLDINGS_V2";
const OLD_HOLD_KEY = "DWL_HOLDINGS_V1";
try {
  localStorage.removeItem("DWL_LW_CACHE_V1");
  localStorage.removeItem("DWL_LW_CACHE_V2");
  localStorage.removeItem("DWL_LW_CACHE_V3");
} catch (_) {}

const POOL_MIN_TOTAL_SCORE = {
  DRAGON: 65,
  KW_RES: 60,
  KW_START: 55,
  KW_SEED: 50,
  SLOW_BULL: 60,
  T_SWING: 58,
};
const ENGINE_CN = {
  DRAGON: "低位龙头",
  KW_RES: "关键词共振",
  KW_START: "底部启动",
  KW_SEED: "圆弧大底",
  SLOW_BULL: "稳健慢牛",
  T_SWING: "T+1强势反包",
  DIAG: "自选体检",
};
const KW_GLOSSARY = {
  "破底翻": "破底翻 = 主力故意砸穿20日箱底吓出恐慌盘后放量拉回（假跌破真洗盘，坑底止损极近）",
  "破翻": "破翻 = 主力故意砸穿20日箱底吓出恐慌盘后放量拉回（假跌破真洗盘，坑底止损极近）",
  "突": "突 = 底部/平台蓄势整理后的第一根放量突破阳线（T+1主力核心）",
  "攻": "攻 = 筹码锁仓后的右侧强势加速拉升阳线（T+1主力核心）",
  "推": "推 = 连续2~4天小碎步温和放量推升，主力控盘稳",
  "吸": "吸 = 强势股缩量回踩5日线健康洗盘，适合低吸",
  "底启": "底启 = 长期低位横盘后的第一根放量破冰启动阳线（冰点修复胜率高）",
  "圆弧底": "圆弧底 = 年内低位+四线粘合+脚下厚底峰，适合3~5日潜伏拿先手",
  "底": "底 = 跌无可跌的衰竭抗跌低点，适合3~5日左侧潜伏",
  "初段慢牛": "初段慢牛 = 60日涨幅小+贴主力成本+低回撤，适合3~5日小波段",
  "中段稳牛": "中段稳牛 = 沿5/10日线流畅慢升，只做缩量回踩波段低吸",
  "T+1低吸": "T+1强势反包 = 近7日涨停/强阳基因+缩量回踩5/10线获承接，须配老王暗盘托底+主线板块",
  "做T": "T+1强势反包 = 近7日涨停/强阳基因+缩量回踩5/10线获承接，博次日反包冲高+3.2%~+5.8%",
  "强板": "强板 = 低位首/二板+五灯以上多图共振，次日冲高+3.5%~+6.5%阶梯锁利",
  "逆势龙": "逆势龙 = 主板冰点下的3图/6灯+老王双入真龙活口，冰点修复高弹性（限5-10%轻试）",
  "准龙": "准龙 = 盘中光头逼近涨停的强攻标的，破分时均价立刻放弃",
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

// 美股 6 大强关联行业映射
const US_SECTOR_MAP = {
  "AI算力": ["通信设备", "计算机设备", "IT服务", "软件开发", "元件", "半导体", "电子"],
  "半导体": ["半导体", "元件", "电子元件", "消费电子", "光学光电子", "电子"],
  "石油": ["油气开采", "石油行业", "石油石化", "油服工程", "燃气"],
  "黄金": ["贵金属", "工业金属", "有色金属", "小金属"],
  "军工": ["军工", "航天航空", "国防军工", "船舶制造"],
  "游戏": ["游戏", "文化传媒", "传媒", "影视院线", "互联网服务"],
};

// V11.6 近 15 天公告高危排雷关键词
const ANN_MINE_RE = /减持|立案|警示|预亏|问询|解禁|质押|退市|违约|处罚|违规|冻结|诉讼|亏损/;
const ANN_TTL_MS = 12 * 3600 * 1000;

const RR_HIGH_GOOD = 1.20;
const RR_NORMAL_OK = 0.75;
const RR_HARD_BLOCK = 0.65;
const HARD_RES_WARN_PCT = 2.0;

const FEATURED_MIN_SCORE = 66;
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
let OPEN_CHART_CODE = null;
let MODAL_TAB = "brief";
let VIEW_TAB = "strict";
let USER_CHOSE_TAB = false;
let IND_FETCHING = false;
let ANN_FETCHING = false;
let SHOW_AUCTION_MANUAL = false;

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

// ==================== V11.6 老王行情中枢（宏观 + 涨停情绪梯队 + 美股强映射 + 板块 + 热榜） ====================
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

function getAnnCache() {
  try { const obj = JSON.parse(localStorage.getItem(ANN_CACHE_KEY) || "{}"); return (obj && typeof obj === "object") ? obj : {}; } catch (_) { return {}; }
}
function saveAnnCache(mp) { try { localStorage.setItem(ANN_CACHE_KEY, JSON.stringify(mp || {})); } catch (_) {} }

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

  const highBomb = Boolean(z && ((z.rate != null && Number(z.rate) >= 38.0) || (z.r1 != null && Number(z.r1) < 50.0)));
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
    title = `☀️ 老王中枢偏暖（主力${m.mf ?? "-"}亿 · 成交同比${m.amtd != null && m.amtd > 0 ? "+" : ""}${m.amtd ?? "-"}亿 · 顺主线操作）`;
  }
  return { ready: true, level, title, retreat, caution, highBomb, lowHeight, nukeStocks, overhotStocks };
}

function evaluateHubFactor(r, hub) {
  const empty = { delta: 0, secStatus: "none", secName: "", secFlow: null, secZt: 0, secDivAbsorb: false, hotStatus: "none", hotItem: null, usStatus: "none", badges: [], desc: "" };
  if (!hub) return empty;
  const code = String(r.code || "").trim();
  const ind = String(r.real_industry || "").trim();
  const topList = Array.isArray(hub.top) ? hub.top : [];
  const botList = Array.isArray(hub.bot) ? hub.bot : [];
  const hotList = Array.isArray(hub.hot) ? hub.hot : [];
  const usList = Array.isArray(hub.us) ? hub.us : [];

  let delta = 0;
  let secStatus = "none", secName = "", secFlow = null, secZt = 0, secDivAbsorb = false;
  const badges = [];
  const notes = [];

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

    // 美股 6 大强关联行业映射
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

  let hotStatus = "none", hotItem = null;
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
      notes.push(`热榜第${hitHot.rk}名但新粉占比达${nf.toFixed(1)}%，散户蜂拥接盘防次日闷杀`);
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

  // V11.6 公告雷徽章
  if (r._annMine && r._annMine.hit) {
    badges.push({ cls: "ann-mine", txt: "💣公告雷" });
    notes.push(`近15天公告命中【${r._annMine.kw}】：${r._annMine.title}`);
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
    const rateCls = (z.rate != null && z.rate >= 38) ? "grn" : "red";
    const r1Txt = z.r1 != null ? ` · 首板封<b class="${z.r1 < 50 ? 'grn' : 'red'}">${z.r1}%</b>` : "";
    chips.push(`<span class="hm-chip">🔥涨停情绪 封<b class="red">${z.zt ?? "-"}</b>/炸${z.zb ?? "-"} · 炸板率<b class="${rateCls}">${z.rate ?? "-"}%</b> · 最高<b class="ylw">${z.max ?? "-"}板</b>${r1Txt}</span>`);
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

// ==================== V11.5 9:25 集合竞价一锤定音面板 ====================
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
  const targets = rows.filter(r => isRowHold(r) || r.dragon_rank > 0 || r.buy_rank > 0 || r.pool_type === "DRAGON");
  if (!targets.length) {
    el.innerHTML = `<div class="auc-hd"><span>🔔 9:25 集合竞价一锤定音面板</span><button class="btn-mini btn-gray" onclick="SHOW_AUCTION_MANUAL=false;renderAuctionBar()">收起</button></div><div>当前暂无持仓股或今日精选/龙头标的。</div>`;
    return;
  }

  const itemsHtml = targets.slice(0, 8).map(r => {
    const chg = Number(r.change_pct || 0);
    const isH = isRowHold(r);
    const z = getLiveZones(r);
    const px = Number(r.price || 0);
    let cls = "", verdict = "";
    if (isH) {
      if (chg <= -3.0 || (z.stop_line > 0 && px > 0 && px < z.stop_line)) {
        cls = "danger"; verdict = "🚨 竞价核按/破红线：9:28挂单抢跑，9:30反抽无力直接砍！";
      } else if (z.sell_lo > 0 && px >= z.sell_lo) {
        cls = "good"; verdict = "💰 竞价直接冲入橙卖区：9:28挂单止盈落袋一半！";
      } else {
        verdict = "🛡️ 竞价平稳：开盘守分时均价与红线，不恐慌乱卖。";
      }
    } else {
      if (chg > 6.0) { cls = "danger"; verdict = "🛑 高开>6%：获利盘兑现风险极大，严禁顶板追高！"; }
      else if (chg < -2.5) { cls = "danger"; verdict = "🛑 低开走弱：放弃接力，严防核按。"; }
      else if (chg >= -0.5 && chg <= 3.5) { cls = "good"; verdict = "✅ 黄金开盘区间(-0.5%~+3.5%)：9:35看站稳分时均线不砸盘再轻跟！"; }
      else { verdict = "👀 中性开盘：等9:35确认承接与均线方向。"; }
    }
    return `<div class="auc-item ${cls}"><span><b>${isH ? "💼持仓 " : "🎯备选 "}${esc(r.name)}(${esc(r.code)})</b> · 现/开 <b>${px.toFixed(2)}</b> (<b class="${chg>=0?'up':'down'}">${chg>=0?'+':''}${chg.toFixed(2)}%</b>)</span><span>${verdict}</span></div>`;
  }).join("");

  el.innerHTML = `
    <div class="auc-hd">
      <span>🔔 9:25 集合竞价一锤定音（持仓抢跑 / 龙头初筛 · 买新股建议9:35确认均线）</span>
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

// ==================== V11.6 近 15 天公告免费自动扫雷（东财 JSONP） ====================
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
      resolve(val || { hit: false });
    };
    const timer = setTimeout(() => finish({ hit: false }), 4500);
    window[cbName] = (res) => {
      clearTimeout(timer);
      try {
        const list = (res && res.data && Array.isArray(res.data.list)) ? res.data.list : [];
        const cutoffMs = Date.now() - 15 * 86400 * 1000;
        for (let i = 0; i < list.length; i++) {
          const it = list[i];
          const title = String(it.title || it.title_ch || "").trim();
          const dtStr = String(it.notice_date || it.display_time || "").slice(0, 10);
          const dtMs = dtStr ? Date.parse(dtStr) : Date.now();
          if (dtMs && dtMs < cutoffMs) continue;
          const m = title.match(ANN_MINE_RE);
          if (m) return finish({ hit: true, kw: m[0], title, date: dtStr });
        }
      } catch (_) {}
      finish({ hit: false });
    };
    sc.onerror = () => { clearTimeout(timer); finish({ hit: false }); };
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

// ==================== 四层数据时效雷达 & 全主板真实广度横幅 ====================
function renderFreshnessBar() {
  const ctx = getLiveTimeContext();
  const rows = STATE.rows || [];
  const nowMs = Date.now();

  const qBtn = document.getElementById("frQuoteBtn");
  const qTxt = document.getElementById("frQuoteTxt");
  if (qBtn && qTxt) {
    const qGapSec = LAST_LIVE_MS > 0 ? Math.round((nowMs - LAST_LIVE_MS) / 1000) : 999;
    if (!AUTO_LIVE) { qBtn.className = "fr-chip warn"; qTxt.textContent = `⏸ 现价暂停(${LAST_LIVE_TIME})`; }
    else if (LAST_LIVE_MS > 0 && qGapSec > 45 && ctx.isLive) { qBtn.className = "fr-chip warn"; qTxt.textContent = `⚠️ 现价滞后${qGapSec}秒`; }
    else { qBtn.className = "fr-chip ok"; qTxt.textContent = `🟢 现价 ${LAST_LIVE_TIME}`; }
  }

  const sBtn = document.getElementById("frScanBtn");
  const sTxt = document.getElementById("frScanTxt");
  if (sBtn && sTxt) {
    if (CLOUD_RUNNING_MODE === "screen_and_watch") {
      const sec = Math.max(1, Math.round((nowMs - CLOUD_START_MS) / 1000));
      sBtn.className = "fr-chip busy"; sTxt.textContent = `⏳ 全扫中(${sec}秒)`;
    } else {
      const sp = parseTsParts(STATE.scan_ts);
      const sAge = calcTradingMinsJs(STATE.scan_ts);
      if (!sp) { sBtn.className = "fr-chip"; sTxt.textContent = `🟣 全扫 未记录`; }
      else if (sAge >= 9999) { sBtn.className = "fr-chip danger"; sTxt.textContent = `🔴 全扫 ${sp.dateStr.slice(5)} ${sp.hmStr}(跨日)`; }
      else if (!ctx.isLive) { sBtn.className = "fr-chip ok"; sTxt.textContent = `🟣 全扫 ${sp.hmStr}(收盘定格)`; }
      else if (sAge >= SCAN_WARN_MINS) { sBtn.className = "fr-chip warn"; sTxt.textContent = `🟠 全扫 ${sp.hmStr}(已过${sAge}分)`; }
      else { sBtn.className = "fr-chip ok"; sTxt.textContent = `🟣 全扫 ${sp.hmStr}(${sAge}分前${ctx.isLunch ? "·午休" : ""})`; }
    }
  }

  const tBtn = document.getElementById("frTechBtn");
  const tTxt = document.getElementById("frTechTxt");
  if (tBtn && tTxt) {
    if (CLOUD_RUNNING_MODE === "watch_only" || CLOUD_RUNNING_MODE === "ocr_and_watch") {
      const sec = Math.max(1, Math.round((nowMs - CLOUD_START_MS) / 1000));
      tBtn.className = "fr-chip busy"; tTxt.textContent = `⏳ 四图重算(${sec}秒)`;
    } else {
      const tp = parseTsParts(STATE.tech_ts);
      const tAge = calcTradingMinsJs(STATE.tech_ts);
      const anyStale = rows.some(isRowStaleTech);
      if (anyStale || (tAge !== null && tAge >= 9999)) { tBtn.className = "fr-chip danger"; tTxt.textContent = `🔴 四图 ${STATE.tech_date || "昨日"}过期`; }
      else if (!tp) { tBtn.className = "fr-chip"; tTxt.textContent = `☁️ 四图 ${STATE.update_time || "--"}`; }
      else if (!ctx.isLive) { tBtn.className = "fr-chip ok"; tTxt.textContent = `☁️ 四图 ${tp.hmStr}(收盘定格)`; }
      else if (tAge >= TECH_WARN_MINS) { tBtn.className = "fr-chip warn"; tTxt.textContent = `🟠 四图 ${tp.hmStr}(已过${tAge}分)`; }
      else { tBtn.className = "fr-chip ok"; tTxt.textContent = `☁️ 四图 ${tp.hmStr}(${tAge}分前${ctx.isLunch ? "·午休" : ""})`; }
    }
  }

  const lBtn = document.getElementById("frLwBtn");
  const lTxt = document.getElementById("frLwTxt");
  if (lBtn && lTxt) {
    let missCnt = 0, expCnt = 0, warnCnt = 0, okCnt = 0;
    rows.forEach(r => {
      const hasLw = (r.lw_mingpan != null && String(r.lw_mingpan).trim() !== "") || (r.lw_anpan != null && String(r.lw_anpan).trim() !== "");
      if (!hasLw) { if (!isRowKick(r)) missCnt++; }
      else if (r._lwExp) expCnt++;
      else if (r._lwWarn) warnCnt++;
      else okCnt++;
    });
    const needCnt = missCnt + expCnt;
    if (expCnt > 0) { lBtn.className = "fr-chip danger"; lTxt.textContent = `🔴 老王 ${expCnt}过期/${missCnt}待验`; }
    else if (missCnt > 0 || warnCnt > 0) { lBtn.className = "fr-chip warn"; lTxt.textContent = `🟡 老王 ${missCnt}待验/${warnCnt}待复验`; }
    else if (rows.length > 0) { lBtn.className = "fr-chip ok"; lTxt.textContent = `🟢 老王 ${okCnt}/${rows.length}新鲜`; }
    else { lBtn.className = "fr-chip"; lTxt.textContent = `⚡ 老王 空池`; }
    const actEl = lBtn.querySelector(".fr-act");
    if (actEl) actEl.textContent = needCnt > 0 ? `验这${needCnt}只` : (warnCnt > 0 ? `复验${warnCnt}只` : "全部复验");
  }
}

function renderBreadthBar() {
  const el = document.getElementById("breadthBar");
  if (!el) return;
  const mb = STATE.market_breadth;
  if (!mb || !mb.total) { el.className = "breadth-bar"; return; }
  const tp = parseTsParts(mb.ts);
  const tsTxt = tp ? tp.hmStr : "";
if (mb.is_freeze) {
    el.className = "breadth-bar show freeze";
    el.innerHTML = `<span>🥶 <b>冰点窗口·仓位可放至1.3倍</b>：上涨 <b>${mb.up_ratio}%</b>（涨${mb.up_cnt}/跌${mb.down_cnt} · 涨停${mb.zt_cnt}/<b>跌停${mb.dt_cnt}家</b>）</span><span>🔥 V12.0验真均益+1.02%（第3天+0.81%）：低位龙头开放「55分批格局」吃主升浪（${tsTxt}）</span>`;
  } else if (mb.is_diverge) {
    el.className = "breadth-bar show diverge";
    el.innerHTML = `<span>🚫 <b>分化绞肉机·禁开新仓</b>：上涨 <b>${mb.up_ratio}%</b>（涨${mb.up_cnt}/跌${mb.down_cnt} · 涨停${mb.zt_cnt}/跌停${mb.dt_cnt}家）</span><span>🛑 V12.0验真分化均亏-0.28%：已自动锁死自动选股绿买区，严禁手痒追高（${tsTxt}）</span>`;
  } else {
    el.className = "breadth-bar show warm";
    el.innerHTML = `<span>☀️ <b>暖盘短跑窗口·见好就收</b>：上涨 <b>${mb.up_ratio}%</b>（涨${mb.up_cnt}/跌${mb.down_cnt} · 涨停${mb.zt_cnt}/跌停${mb.dt_cnt}家）</span><span>✅ V12.0验真暖盘均益+0.21%（第3天-0.35%）：正常仓位聚焦低位龙头/共振，次日冲高落袋不恋战（${tsTxt}）</span>`;
  }
}

function normalizePoolTypeJs(ptRaw) {
  const pt = String(ptRaw || "DIAG");
  if (pt === "DRAGON_BOARD" || pt === "QUASI_BOARD") return "DRAGON";
  if (pt === "RIGHT" || pt === "MID_START") return "KW_RES";
  if (pt === "BOTTOM_START") return "KW_START";
  if (pt === "BOTTOM_SEED") return "KW_SEED";
  if (pt === "TREND_BULL") return "SLOW_BULL";
  return pt;
}

function getLiveZones(r) {
  const price = Number(r.price || 0);
  const z0 = (r.zones && typeof r.zones === "object") ? r.zones : null;
  let stopLine = z0 && Number(z0.stop_line) > 0 ? Number(z0.stop_line) : Number(r.price_stop || (price > 0 ? price * 0.95 : 0));
  let buyLo = z0 && Number(z0.buy_lo) > 0 ? Number(z0.buy_lo) : (Number(r.price_xi || 0) > 0 ? Number(r.price_xi) * 0.99 : stopLine * 1.015);
  let buyHi = z0 && Number(z0.buy_hi) > 0 ? Number(z0.buy_hi) : (Number(r.price_xi || 0) > 0 ? Number(r.price_xi) * 1.01 : buyLo * 1.015);
  let sellLo = z0 && Number(z0.sell_lo) > 0 ? Number(z0.sell_lo) : (Number(r.price_sell || r.tom_res || 0) > 0 ? Number(r.price_sell || r.tom_res) : buyHi * 1.045);
  let sellHi = z0 && Number(z0.sell_hi) > 0 ? Number(z0.sell_hi) : sellLo * 1.015;

  stopLine = Math.round(Math.max(stopLine, 0.01) * 100) / 100;
  buyLo = Math.round(Math.max(buyLo, stopLine * 1.005) * 100) / 100;
  buyHi = Math.round(Math.max(buyHi, buyLo * 1.005) * 100) / 100;
  sellLo = Math.round(Math.max(sellLo, buyHi * 1.005) * 100) / 100;
  sellHi = Math.round(Math.max(sellHi, sellLo * 1.005) * 100) / 100;

  const hardRes = (z0 && Number(z0.hard_res) > 0) ? Number(z0.hard_res) : (Number(r.hard_res || 0) > 0 ? Number(r.hard_res) : null);
  const resIsHard = Boolean((z0 && z0.res_is_hard) || r.res_is_hard);
  const hardDistPct = (price > 0 && hardRes && hardRes > 0) ? Math.round(((hardRes - price) / price * 100.0) * 100) / 100 : (resIsHard && price > 0 ? Math.round(((sellLo - price) / price * 100.0) * 100) / 100 : null);
  const pt = normalizePoolTypeJs(r.pool_type);

  return {
    stop_line: stopLine, buy_lo: buyLo, buy_hi: buyHi, sell_lo: sellLo, sell_hi: sellHi,
    bo_lo: z0 && z0.bo_lo ? Number(z0.bo_lo) : null, bo_hi: z0 && z0.bo_hi ? Number(z0.bo_hi) : null,
    t_buy_lo: z0 && z0.t_buy_lo ? Number(z0.t_buy_lo) : buyLo, t_buy_hi: z0 && z0.t_buy_hi ? Number(z0.t_buy_hi) : buyHi,
    t_sell_lo: z0 && z0.t_sell_lo ? Number(z0.t_sell_lo) : sellLo, t_sell_hi: z0 && z0.t_sell_hi ? Number(z0.t_sell_hi) : sellHi,
    hard_res: hardRes, res_is_hard: resIsHard, hard_dist_pct: hardDistPct,
    zone_squeezed: Boolean(pt !== "DRAGON" && resIsHard && ((sellLo - buyHi) / Math.max(buyHi, 0.01) * 100.0) < HARD_RES_WARN_PCT),
    buy_timing: (z0 && z0.buy_timing) || "T日14:30尾盘或盘中回踩绿区站稳分时均价低吸",
    sell_timing: (z0 && z0.sell_timing) || "T+1次日早盘冲入橙区遇滞涨直接落袋，破红线止损",
  };
}

function evaluatePriceAction(r, ctx) {
  const z = getLiveZones(r);
  const price = Number(r.price || 0);
  const pt = normalizePoolTypeJs(r.pool_type);
  const isQuasi = Boolean(r.is_quasi_dragon);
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

  const hardDistPct = z.hard_dist_pct;
  const hitHardCeil = Boolean(hardDistPct !== null && hardDistPct >= 0 && hardDistPct < HARD_RES_WARN_PCT);

  let zoneLoc = "in-hold", zoneLocTxt = "📍蓝区持股/等踩";
  if (price > 0) {
    if (price < z.stop_line) { zoneLoc = "in-stop"; zoneLocTxt = "📍已破红线止损"; }
    else if (price <= z.buy_hi) { zoneLoc = "in-buy"; zoneLocTxt = pt === "T_SWING" ? "📍入反包绿买区" : "📍已入绿买区"; }
    else if (price >= z.sell_lo) { zoneLoc = "in-sell"; zoneLocTxt = pt === "DRAGON" ? "📍强板冲锋区" : "📍入橙卖压区"; }
  }

  let state = "NORMAL_GOOD", tag = "✅ 高赔率划算", shortDesc = "上方空间大于止损，次日冲高赔率划算";
  let blockChase = false, liveFuse = false, fuseReason = "";

  if (price <= 0) {
    return { z, zoneLoc, zoneLocTxt, state: "NO_DATA", tag: "等待行情", shortDesc: "-", upsidePct: null, downsidePct: null, liveRR: null, hardDistPct: null, blockChase: false, liveFuse: false, fuseReason: "", liveUpperShd: 0, dropFromHighPct: 0 };
  }

  if (pt === "DRAGON" && isQuasi) {
    if (!isZt && (!vwapHold || dropFromHighPct >= 1.8)) {
      state = "QUASI_FAIL"; tag = "❌ 准龙冲板失败"; shortDesc = "盘中破均价或回落超1.8%，冲板失败立刻弃"; blockChase = true; liveFuse = true; fuseReason = shortDesc;
    } else {
      state = "DRAGON_ATTACK"; tag = "🚀 准龙冲板(免乖离)"; shortDesc = "光头强势逼近涨停，守均价轻试，破均立刻弃"; blockChase = false;
    }
  } else if (price < z.stop_line) {
    state = "BELOW_STOP"; tag = "🚨 跌破红色止损区"; shortDesc = `现价 ${price.toFixed(2)} 已破止损死线 ${z.stop_line.toFixed(2)}，严禁抄底接刀`; blockChase = true; liveFuse = true; fuseReason = shortDesc;
  } else if (!isZt && pt !== "T_SWING" && todayRes > 0 && dayHigh >= todayRes * 1.005 && price < todayRes && !vwapHold) {
    state = "FAKE_BO"; tag = "🛑 实时假突破熔断"; shortDesc = `盘中刺穿压力 ${todayRes.toFixed(2)} 后砸回且破均价，诱多严禁接盘`; blockChase = true; liveFuse = true; fuseReason = shortDesc;
  } else if (!isZt && ctx && ctx.isLive && ctx.timePhase !== "CALL_AUCTION" && dropFromHighPct >= 2.5 && liveUpperShd >= 0.42) {
    state = "LONG_SHD_TRAP"; tag = "⚠️ 实时长上影诱多"; shortDesc = `较日高 ${dayHigh.toFixed(2)} 回落 ${dropFromHighPct.toFixed(1)}% 且上影占 ${(liveUpperShd * 100).toFixed(0)}%，抛压重勿追`; blockChase = true; liveFuse = true; fuseReason = shortDesc;
  } else if (pt === "DRAGON") {
    state = isZt ? "DRAGON_LOCK" : "DRAGON_BOMB";
    tag = isZt ? "🚀 龙头封板(免乖离)" : (vwapHold ? "🟠 炸板回踩均价" : "🚨 炸板破均价");
    shortDesc = isZt ? "封死涨停板，次日平~+3%强承接可轻跟，冲+3.5%~+6.5%阶梯锁利" : "涨停已打开，严盯分时均价";
    blockChase = !isZt;
    if (!isZt && !vwapHold) { liveFuse = true; fuseReason = "炸板并跌破分时均价，立刻放弃"; }
  } else if (pt === "T_SWING") {
    if (price >= z.sell_lo || chg >= 3.8) {
      state = "T_HIGH_SELL"; tag = "🟠 入反包橙区·勿追"; shortDesc = `已冲入反包目标橙区 ${z.sell_lo.toFixed(2)}~${z.sell_hi.toFixed(2)}，有仓落袋，空仓严禁追`; blockChase = true;
    } else if (price <= z.buy_hi && (liveRR === null || liveRR >= RR_HARD_BLOCK)) {
      state = "T_LOW_BUY"; tag = "🔄 已入反包绿买区"; shortDesc = `缩量回踩绿区 ${z.buy_lo.toFixed(2)}~${z.buy_hi.toFixed(2)}（赔率 ${liveRR != null ? liveRR.toFixed(2) : "-"}），需配老王暗盘托底+主线`; blockChase = false;
    } else if (liveRR !== null && liveRR >= RR_NORMAL_OK && !hitHardCeil) {
      state = "T_MID_OK"; tag = "✅ 反包贴线·正常可博"; shortDesc = `回踩贴线（赔率 ${liveRR.toFixed(2)}，肉+${upsidePct != null ? upsidePct.toFixed(1) : "-"}%），须配老王暗盘与主线`; blockChase = false;
    } else {
      state = "T_MID_BOX"; tag = "🟠 反包偏高·等回踩"; shortDesc = `现价偏高，赔率仅 ${liveRR != null ? liveRR.toFixed(2) : "-"}；等回踩绿区 ${z.buy_lo.toFixed(2)}~${z.buy_hi.toFixed(2)} 再吸`; blockChase = true;
    }
  } else if (pt === "SLOW_BULL") {
    if (!isZt && (price >= z.sell_lo || chg >= 4.2 || price > z.buy_hi * 1.028 || (liveRR !== null && liveRR < RR_HARD_BLOCK) || hitHardCeil)) {
      state = "OVER_EXTENDED"; tag = "🟠 慢牛偏高·等回踩绿区"; shortDesc = `已脱离5/10线绿区 ${z.buy_lo.toFixed(2)}~${z.buy_hi.toFixed(2)}（赔率 ${liveRR != null ? liveRR.toFixed(2) : "-"}），3-5日慢牛切忌追急拉`; blockChase = true;
    } else {
      state = "GOLDEN_DIP"; tag = (liveRR !== null && liveRR >= RR_HIGH_GOOD) ? "📈 慢牛绿区·波段吸" : "📈 慢牛贴线·波段可博"; shortDesc = `紧贴5/10线绿区 ${z.buy_lo.toFixed(2)}~${z.buy_hi.toFixed(2)}，止损 ${z.stop_line.toFixed(2)}（3-5日波段）`; blockChase = false;
    }
} else if (price >= z.sell_hi * 1.012 && (vwapHold || isZt)) {
    state = "BREAKOUT_VALID"; tag = "🚀 突破橙区·顶底互换"; shortDesc = `放量站稳原压力 ${z.sell_hi.toFixed(2)} 上方，旧压转新撑，持仓格局、空仓等回踩吸`; blockChase = !isZt && chg >= 5.5;
  } else if (!isZt && chg >= 5.5) {
    state = "OVER_EXTENDED"; tag = "🟠 今日涨急·等回踩绿区"; shortDesc = `今日已涨 +${chg.toFixed(1)}% 远离绿买区 ${z.buy_lo.toFixed(2)}~${z.buy_hi.toFixed(2)}，追高次日易洗盘，等回踩再吸`; blockChase = true;
  } else if (!isZt && price >= z.sell_lo * 1.005) {
    state = "NEAR_PRESSURE"; tag = "🟠 已入橙卖区·勿追高"; shortDesc = `现价已抵近/进入橙卖区 ${z.sell_lo.toFixed(2)}，空仓等回踩绿区 ${z.buy_lo.toFixed(2)}~${z.buy_hi.toFixed(2)} 再动手`; blockChase = true;
  } else if (liveRR !== null && liveRR >= RR_HIGH_GOOD) {
    state = "WEAK_MOMENTUM"; tag = "⚠️ 弱动量(赔率≥1.20)"; shortDesc = `V12.0实锤：高赔率(${liveRR.toFixed(2)})多为缺资金超跌弱票(回测均亏-0.13%)，禁占精选头牌`; blockChase = false;
  } else if (price <= z.buy_hi) {
    state = "GOLDEN_DIP"; tag = (liveRR !== null && liveRR < RR_NORMAL_OK) ? "🟢 绿买强动量区(<0.75)" : "🟢 已入绿买区·可博"; shortDesc = `现价落在绿买区 ${z.buy_lo.toFixed(2)}~${z.buy_hi.toFixed(2)}，资金动量扎实(赔率 ${liveRR != null ? liveRR.toFixed(2) : "-"})`; blockChase = false;
  } else {
    state = "NORMAL_GOOD"; tag = (liveRR !== null && liveRR < RR_NORMAL_OK) ? "🔥 强动量接力区(<0.75)" : "✅ 正常动量可博(<1.20)"; shortDesc = `V12.0实锤：赔率<1.20区资金接力强(回测均益+0.28%~+0.31%)，守红线 ${z.stop_line.toFixed(2)} 博弈`; blockChase = false;
  }

  const weakMomentum = Boolean(pt !== "DRAGON" && pt !== "SLOW_BULL" && pt !== "KW_SEED" && liveRR !== null && liveRR >= RR_HIGH_GOOD);
  return { z, zoneLoc, zoneLocTxt, state, tag, shortDesc, upsidePct, downsidePct, liveRR, hardDistPct, blockChase, liveFuse, fuseReason, liveUpperShd, dropFromHighPct, weakMomentum };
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
    return { cost, peak, ddLimit, peakPnl, ddFromPeak: 0, trailPrice, pnl: 0, level: "ok", diagTitle: "⏳ 等待行情同步", diagAdvice: "等待最新实时价格", label: "🛡️ 持仓守防线", tip: "等待行情同步" };
  }

  const pnl = (price - cost) / cost * 100.0;
  const z = (pa && pa.z) ? pa.z : getLiveZones(r);
  const vwapHold = (r.vwap_hold !== false);
  const liveVwap = Number(r.live_vwap || r.vwap || price);
  const isZt = Boolean(r.is_zt) || Number(r.change_pct || 0) >= 9.75;
  const distStopPct = z.stop_line > 0 ? ((price - z.stop_line) / price * 100.0) : 9.9;
  const todayStr = getEffectiveTradeDate() || getBjPartsNow().dateStr;
  const boughtEarlier = Boolean(r.hold_date && todayStr && r.hold_date < todayStr);
  const chg = Number(r.change_pct || 0);
  const er10 = Number(r.er10 ?? 0);
  const mpW = parseToWan(r.lw_mingpan), apW = parseToWan(r.lw_anpan);
  const lwTrap = (!isNaN(mpW) && !isNaN(apW) && mpW > 0 && apW < 0);
  const lwDualOut = (!isNaN(mpW) && !isNaN(apW) && mpW < 0 && apW < 0);

  if (r.has_fatal_risk || (z.stop_line > 0 && price < z.stop_line) || pnl <= -5.0 || (pa && (pa.state === "FAKE_BO" || pa.state === "LONG_SHD_TRAP") && !isZt)) {
    const lbl = r.has_fatal_risk ? "🚨 确认破位·排雷走" : (price < z.stop_line ? `🚨 确认破位·破止损(${z.stop_line.toFixed(2)})` : (pnl <= -5.0 ? "🚨 触-5%硬止损" : "🚨 冲高回落破位"));
    const adv = "【状态4·确认破位走坏】上涨逻辑已被破坏，按纪律立刻认错离场，严禁把超短拖成长线深套。";
    return { cost, peak, ddLimit, peakPnl, ddFromPeak, trailPrice, pnl, level: "danger", diagTitle: "🚨 确认破位走坏（立刻认错）", diagAdvice: adv, label: lbl, tip: adv };
  }
  if (peakPnl >= 4.0 && ddFromPeak >= ddLimit && !isZt) {
    const adv = `较最高 ${peak.toFixed(2)} 已回撤破 ${trailPrice.toFixed(2)}，立刻锁住 ${pnl >= 0 ? "+" : ""}${pnl.toFixed(1)}% 利润！`;
    return { cost, peak, ddLimit, peakPnl, ddFromPeak, trailPrice, pnl, level: pnl >= 0 ? "profit" : "danger", diagTitle: "💰 触发移动回撤止盈", diagAdvice: adv, label: `⚠️ 触回撤线(-${ddFromPeak.toFixed(1)}%)`, tip: adv };
  }
  if (peakPnl >= 5.0 && pnl <= 0.5 && !isZt) {
    const adv = `最高曾盈 +${peakPnl.toFixed(1)}% 现回吐至成本附近，严禁盈利变亏损，立刻平盘保本走！`;
    return { cost, peak, ddLimit, peakPnl, ddFromPeak, trailPrice, pnl, level: "danger", diagTitle: "🛡️ 触发保本底线", diagAdvice: adv, label: "🛡️ 触保本底线", tip: adv };
  }
  if (pa && pa.state === "BREAKOUT_VALID") {
    const adv = `放量站稳压力区 ${z.sell_hi.toFixed(2)} 上方，顶底互换继续格局，守好回撤线 ${trailPrice.toFixed(2)}。`;
    return { cost, peak, ddLimit, peakPnl, ddFromPeak, trailPrice, pnl, level: "ok", diagTitle: "🔥 突破橙区·格局拿住", diagAdvice: adv, label: `🔥 突破格局(+${pnl.toFixed(1)}%)`, tip: adv };
  }
  if (z.sell_lo > 0 && price >= z.sell_lo && !isZt) {
    const adv = `现价已冲入橙色卖出区 ${z.sell_lo.toFixed(2)}~${z.sell_hi.toFixed(2)}，T+1超短达标！逢冲高滞涨立刻兑现落袋。`;
    return { cost, peak, ddLimit, peakPnl, ddFromPeak, trailPrice, pnl, level: "profit", diagTitle: "💰 达橙区目标·落袋兑现", diagAdvice: adv, label: `💰 入橙区止盈(${z.sell_lo.toFixed(2)})`, tip: adv };
  }
  if (pnl >= 5.0 && !vwapHold && !isZt) {
    const adv = `浮盈 +${pnl.toFixed(1)}% 且跌破分时均价 ${liveVwap.toFixed(2)}，防利润回吐先兑现大半！`;
    return { cost, peak, ddLimit, peakPnl, ddFromPeak, trailPrice, pnl, level: "profit", diagTitle: "💰 浮盈破均·先落袋", diagAdvice: adv, label: "💰 浮盈破均止盈", tip: adv };
  }
  if (pnl < 0 && (distStopPct <= 1.3 || lwTrap || (!vwapHold && chg <= -2.5))) {
    const adv = `【状态3·破位边缘警戒】现价距红线 ${z.stop_line.toFixed(2)} 仅剩 ${Math.max(distStopPct, 0).toFixed(1)}%${lwTrap ? " 且老王明拉暗砸" : ""}！严禁补仓，若30分钟拉不回均价 ${liveVwap.toFixed(2)} 立刻止损。`;
    return { cost, peak, ddLimit, peakPnl, ddFromPeak, trailPrice, pnl, level: "danger", diagTitle: "⚠️ 破位边缘警戒（严禁补仓）", diagAdvice: adv, label: "⚠️ 破位边缘·禁补仓", tip: adv };
  }
  if (boughtEarlier && pnl < 1.2 && (!vwapHold || chg < -0.5 || er10 < 0 || lwDualOut)) {
    const adv = `【状态2·短期难挣钱(弱势磨人)】已到T+1次日但未现冲高动能且${!vwapHold ? "压在分时均价下方" : "走势偏弱"}；建议逢反抽均价 ${liveVwap.toFixed(2)} 或平盘附近主动换强票，别死耗！`;
    return { cost, peak, ddLimit, peakPnl, ddFromPeak, trailPrice, pnl, level: "profit", diagTitle: "⏳ T+1走弱·短期难挣钱（反抽换股）", diagAdvice: adv, label: "⏳ 磨人难涨·反抽换股", tip: adv };
  }
  if (pnl < 0) {
    const adv = `【状态1·正常洗盘波动】当前小亏 ${pnl.toFixed(2)}%，但未破红线 ${z.stop_line.toFixed(2)}、无爆量出逃与硬排雷，耐心拿住守红线！`;
    return { cost, peak, ddLimit, peakPnl, ddFromPeak, trailPrice, pnl, level: "ok", diagTitle: "🟢 正常洗盘波动（拿住守红线）", diagAdvice: adv, label: `🟢 正常洗盘(${pnl.toFixed(1)}%)`, tip: adv };
  }
  const adv = pnl >= 5.0
    ? `浮盈 +${pnl.toFixed(1)}%，底线上移至成本 ${cost.toFixed(2)} 保本；冲入橙区 ${z.sell_lo.toFixed(2)} 落袋，破回撤线 ${trailPrice.toFixed(2)} 锁利。`
    : `持仓健康浮盈 +${pnl.toFixed(1)}%，继续盯紧橙区目标 ${z.sell_lo.toFixed(2)}~${z.sell_hi.toFixed(2)} 兑现，防守红线 ${z.stop_line.toFixed(2)}。`;
  return { cost, peak, ddLimit, peakPnl, ddFromPeak, trailPrice, pnl, level: "ok", diagTitle: pnl >= 5.0 ? "📈 浮盈保本·冲橙区兑现" : "🛡️ 持仓健康·等冲高落袋", diagAdvice: adv, label: `🛡️ 持仓 +${pnl.toFixed(1)}%`, tip: adv };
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
          if (costVal > 0) { x.hold_cost = costVal; x.hold_peak = peakVal; x.hold_dd_pct = ddVal; x.hold_date = x.hold_date || holdDate; x.source = "manual"; }
          else { delete x.hold_cost; delete x.hold_peak; delete x.hold_dd_pct; delete x.hold_date; }
        }
      });
      return list;
    }, costVal > 0 ? `设置持仓守护 ${code}` : `清除持仓 ${code}`, []);
    return { ok: true };
  } catch (e) { return { ok: false, err: explainGhError(e) }; }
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
  if (r) { r.hold_cost = costVal; r.hold_peak = peakVal; r.hold_dd_pct = ddVal; r.hold_date = r.hold_date || todayStr; r.source = "manual"; }
  closeModal("holdModal");
  recomputeAndSortAll(); renderTable();
  if (OPEN_CHART_CODE === code) updateOpenModalLiveDom();
  showStatus(`⏳ 已记录 ${code} 持仓成本 ${costVal.toFixed(2)}（回撤线 ${ddVal}%），正在同步云端开启钉钉守护...`, false);
  const res = await syncHoldingToPool(code, costVal, peakVal, ddVal, todayStr);
  const dOk = await persistStateToGitHub();
  if (res.ok && dOk) showStatus(`✅ ${code} 持仓已同步云端（成本 ${costVal.toFixed(2)} / 回撤线 ${ddVal}%），后台将自动钉钉守护！`, false);
  else showStatus(`⚠️ ${code} 持仓已存本机，云端同步失败（${esc(res.err || "未绑定遥控器")}），请绑钥匙重存！`, "warn");
}
async function clearHoldingCost() {
  if (!EDIT_HOLD_CODE) return closeModal("holdModal");
  const code = EDIT_HOLD_CODE;
  const cache = getHoldCache();
  cache[code] = { cleared: true };
  saveHoldCache(cache);
  const r = (STATE.rows || []).find(x => String(x.code).trim() === code);
  if (r) { r.hold_cost = null; r.hold_peak = null; r.hold_dd_pct = null; r.hold_date = null; }
  closeModal("holdModal");
  recomputeAndSortAll(); renderTable();
  if (OPEN_CHART_CODE === code) updateOpenModalLiveDom();
  showStatus(`⏳ 已清除 ${code} 持仓标记，正在同步云端停止钉钉监控...`, false);
  const res = await syncHoldingToPool(code, 0, 0, 0, "");
  const dOk = await persistStateToGitHub();
  if (res.ok && dOk) { const c2 = getHoldCache(); delete c2[code]; saveHoldCache(c2); showStatus(`✅ 已彻底清除 ${code} 持仓并同步云端。`, false); }
  else showStatus(`⚠️ 已在本机清除，但云端同步失败（${esc(res.err || "网络超时")}）。`, "warn");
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
  const tc = Number(r.tech_close || 0), p = Number(r.price || 0);
  if (!(tc > 0) || !(p > 0)) return false;
  const pt = normalizePoolTypeJs(r.pool_type);
  if (pt === "DRAGON" && p < tc * (r.is_quasi_dragon ? 0.982 : 0.992)) return true;
  if (["KW_RES", "KW_START", "SLOW_BULL"].includes(pt) && (p - tc) / tc <= -0.025) return true;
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
  const base = Number(r.focus_score || 0);
  const mpW = parseToWan(r.lw_mingpan), apW = parseToWan(r.lw_anpan);
  const hubDelta = (hubFactor && typeof hubFactor.delta === "number") ? hubFactor.delta : 0;
  if (isNaN(mpW) && isNaN(apW)) return Math.max(0, Math.min(100, Math.round(base + hubDelta)));

  const mp = isNaN(mpW) ? 0 : mpW, ap = isNaN(apW) ? 0 : apW, tot = mp + ap;
  const rawAmt = Number(r.raw_amt_wan || r.amt_wan || 0);
  const hasAmt = rawAmt > 0, amt = Math.max(rawAmt, 1.0);
  const apPct = hasAmt ? (ap / amt * 100.0) : 0.0;
  const totPct = hasAmt ? (tot / amt * 100.0) : 0.0;
  const pt = normalizePoolTypeJs(r.pool_type);

  let lwScore = 0.0;
  if (pt === "SLOW_BULL") {
    if (mp > 0 && ap < 0) lwScore = -25.0;
    else if (mp <= 0 && ap <= 0) lwScore = -18.0;
    else if (mp > 0 && ap > 0) lwScore = (!hasAmt || totPct >= 0.8) ? (18.0 + (hasAmt ? Math.min(totPct * 4.0, 17.0) : Math.min(tot / 150.0, 17.0))) : Math.min(totPct * 10.0, 10.0);
    else if (ap > 0) {
      if (tot >= 0 && (!hasAmt || apPct >= 0.8)) lwScore = 16.0 + (hasAmt ? Math.min(apPct * 3.5, 19.0) : Math.min(ap / 150.0, 19.0));
      else if (ap >= Math.abs(mp) * 0.55 && (!hasAmt || apPct >= 0.8)) lwScore = 10.0 + (hasAmt ? Math.min(apPct * 2.5, 12.0) : Math.min(ap / 250.0, 12.0));
      else lwScore = -8.0;
    }
  } else if (pt === "T_SWING") {
    if (mp > 0 && ap < 0) lwScore = -24.0;
    else if (mp <= 0 && ap <= 0) lwScore = (hasAmt && Math.abs(totPct) >= 1.2) ? -18.0 : 4.0;
    else if (mp > 0 && ap > 0) lwScore = 20.0 + (hasAmt ? Math.min(totPct * 3.5, 15.0) : Math.min(tot / 180.0, 15.0));
    else if (ap > 0) lwScore = (tot >= 0 || ap >= Math.abs(mp) * 0.55) ? (18.0 + (hasAmt ? Math.min(apPct * 3.2, 17.0) : Math.min(ap / 180.0, 17.0))) : 4.0;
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

function combineV98AndLaowang(r, ctx, pa, hubMacro, hubFactor) {
  const pt = normalizePoolTypeJs(r.pool_type);
  const isHold = Number(r.hold_cost || 0) > 0;
  const isManual = (r.source === "manual") || isHold;
  const keepPfx = isHold ? "💼 持仓守护" : "📌 自选保留";
  const reject = (tAuto, tManual, reason) => isManual ? [`${keepPfx}·${tManual}`, `持仓/自选不自动踢｜${reason}`, true, 0] : [`❌ 踢出·${tAuto}`, reason, false, 0];

  if (isRowStaleTech(r)) return isManual ? [`${keepPfx}·昨日图待重算`, "新交易日请点「☁️ 云端重算」更新四图与四色区间", true, 0] : ["⏳ 昨日图过期·待重算", "新交易日严禁按昨日图下单，请点「☁️ 云端重算」", true, 0];
  if (isRowIntradayBroken(r, ctx)) return isManual ? [`${keepPfx}·盘中大回撤`, "现价较重算价回落明显，请点「☁️ 云端重算」复核", true, 0] : ["⚠️ 盘中走坏·待重算", "现价大幅回落，禁止沿用旧买点，请点「☁️ 云端重算」", true, 0];
  if (r.has_fatal_risk) return isManual ? [`${keepPfx}·风控预警`, "触发破/炸/雷/落/阴/撤或核按，立刻看红色止损线", true, 0] : ["❌ 踢出·风控排雷", "触发破/炸/雷/落/阴/撤或低开核按，无条件淘汰", false, 0];
  if (pa && pa.liveFuse) {
    if (pt === "DRAGON" && r.is_quasi_dragon) return reject("准龙熔断", "冲板失败", pa.fuseReason || "准龙破均价或回落，立刻放弃");
    return isManual ? [`${keepPfx}·实时熔断`, `15秒实时风控触发｜${pa.fuseReason}`, true, 0] : ["🚨 实时熔断·禁买", pa.fuseReason || "15秒实时风控熔断，严禁开仓", true, 0];
  }
  if (ctx.timePhase === "CALL_AUCTION") return ["🔔 9:25集合竞价·看竞价板", "竞价期看顶部竞价面板防核按，买新股等9:35确认均线", true, 0];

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
    return [`⏳ 老王${expTxt}·待复验`, `老王暗盘${expTxt}，严禁拿旧资金下单，点去老王复验`, true, 0];
  }

  const mp = hasLw ? (isNaN(mpW) ? 0 : mpW) : 0, ap = hasLw ? (isNaN(apW) ? 0 : apW) : 0, tot = mp + ap;
  const rScale = Math.max(Math.min(volRatio, 1.0), 0.25);
  const pctGate = (pt === "SLOW_BULL" || pt === "T_SWING") ? 0.8 : 1.2;
  const wanGate = Math.max(100.0, 250.0 * rScale) * ((pt === "SLOW_BULL" || pt === "T_SWING") ? 0.65 : 1.0);
  const apPct = hasAmt ? (ap / amt * 100.0) : 0.0, totPct = hasAmt ? (tot / amt * 100.0) : 0.0;

  let lwRes = false, lwXi = false, lwWeakNoise = false;
  if (hasAmt) {
    lwRes = hasLw && mp > 0 && ap > 0 && tot >= wanGate && totPct >= pctGate;
    lwXi = hasLw && ap > 0 && mp <= 0 && ap >= wanGate && ap >= Math.abs(mp) * ((pt === "SLOW_BULL" || pt === "T_SWING") ? 0.55 : 0.65) && apPct >= pctGate;
    lwWeakNoise = hasLw && ap > 0 && !lwRes && !lwXi;
  } else {
    lwRes = hasLw && mp > 0 && ap > 0 && tot >= wanGate;
    lwXi = hasLw && ap > 0 && mp <= 0 && ap >= wanGate && ap >= Math.abs(mp) * 0.60;
    lwWeakNoise = hasLw && ap > 0 && !lwRes && !lwXi;
  }
  const lwTrap = hasLw && mp > 0 && ap < 0;
  r._lwStrong = Boolean(lwRes || lwXi);

  const validPools = ["DRAGON", "KW_RES", "KW_START", "KW_SEED", "SLOW_BULL", "T_SWING"];
  if (!validPools.includes(pt)) {
    const tip = r.blocked_reason || "未通过V11.6四核独立入池门槛";
    if (isManual) {
      if (lwRes || lwXi) return [`${keepPfx}·暗盘观察`, `持仓/自选不自动踢｜未触发新买点但${lwRes ? "明暗双入" : "暗盘承接"}，按四色区间盯盘`, true, 0];
      if (lwTrap) return [`${keepPfx}·防诱多`, "持仓/自选不自动踢｜老王明拉暗砸，防回落", true, 0];
      return [`${keepPfx}·区间体检`, `持仓/自选不自动踢｜${tip}`, true, 0];
    }
    return ["❌ 踢出·未过验证", `${tip}，不进入实操池`, false, 0];
  }

  const mb = STATE.market_breadth || {};
  const breadthFreeze = Boolean(mb.is_freeze);
  const breadthDiverge = Boolean(mb.is_diverge);
  const hubRetreat = Boolean(hubMacro && hubMacro.retreat);
  const hubCaution = Boolean(hubMacro && hubMacro.caution);
  const highBomb = Boolean(hubMacro && hubMacro.highBomb);
  const lowHeight = Boolean(hubMacro && hubMacro.lowHeight);
  const hubNote = (hubFactor && hubFactor.desc) ? `｜${hubFactor.desc}` : "";
  const envNote = hubRetreat
    ? "｜⛈️中枢缩量退潮/高标核按压仓"
    : (highBomb ? "｜🧨高炸板绞肉机严禁追高" : (breadthDiverge ? `｜🌀分化轮动(涨${mb.up_ratio}%)严控轻仓` : (breadthFreeze ? `｜🥶冰点修复(涨${mb.up_ratio}%·跌停${mb.dt_cnt || 0})` : (hubCaution ? "｜🌀中枢缩量分化轻仓" : ""))));

  if (pt === "DRAGON" && r.is_quasi_dragon && timePhase === "AFTER_HOURS") return reject("准龙未封失效", "未封板失效", "收盘未封死涨停，准龙信号失效");

  const hitCnt = Number(r.hit_cnt || 0), lights = Number(r.lights || 0), basePos = Number(r.pos_pct || 0);
  const tag = r.hit_word || ENGINE_CN[pt] || pt;
  const lwWarnNote = lwWarn ? `｜⚠️老王已过${lwAge}分建议复验` : "";

  if (timePhase === "EARLY_BAN") {
    if (!hasLw) return [`🔍 早盘异动·${tag}(待验/10点定)`, "9:30-10:00全天候选出票｜可先点老王验资或等10点确认", true, 0];
    if (lwTrap) return reject("早盘诱多", "早盘防诱多", "早盘冲高但老王明拉暗砸，严防高开套人");
    if ((lwRes || lwXi) && (vwapHold || pt === "T_SWING")) return [`🔍 早盘真资·${tag}(限5%试)`, `早盘[${tag}] + 老王${lwRes ? "双入" : "暗吸"}｜最多轻试5%${hubNote}`, true, 5];
    if (!vwapHold) return reject("早盘破均", "早盘破均价", "早盘已跌破分时均价，暂不试错");
    return [`🔍 早盘观察·${tag}(10点定)`, "早盘资金暂未达标，先盯盘等10点", true, 0];
  }

  if (!hasLw) return [`⏳ 待老王验资·${tag}`, `${ENGINE_CN[pt] || ""}技术分${r.focus_score ?? 0}过线·点去老王终审${hubNote}`, true, 0];

const techSc = Number(r.focus_score || 0);
  if (!isManual && techSc < 54) {
    return reject("技分不足54", "技术分偏低", `V12.0硬闸：技术分 ${techSc} < 54分（2年回测低于54分全线负期望杂毛），直接拦截淘汰`);
  }
  if (!isManual && breadthDiverge) {
    return ["🚫 分化绞肉机·锁死绿买区", `V12.0总闸：全主板分化市(涨${mb.up_ratio}%·回测均亏-0.28%)禁开新仓，管住手空仓观望`, true, 0];
  }

  const finalScore = calcFinalRankScoreJs(r, hubFactor);
  const minTotReq = Number(r.min_total_score || POOL_MIN_TOTAL_SCORE[pt] || 60);
  const scoreTag = `｜总分${finalScore}/线${minTotReq}`;
  const lossWarn = r.is_loss ? "｜[亏股禁精选]" : "";
  const checkScoreGate = () => finalScore < minTotReq ? reject("分低淘汰", "综合分未达标", `${ENGINE_CN[pt] || ""}总分${finalScore}低于留池门槛(${minTotReq}分)${hubNote}，淘汰`) : null;
  const capPos = (p) => {
    let pOut = p;
    if (timePhase === "INTRADAY") pOut = Math.max(5, Math.floor((pOut * 0.5) / 5) * 5);
    if (hubRetreat || highBomb) pOut = Math.max(5, Math.floor((pOut * 0.5) / 5) * 5);
    else if (hubCaution) pOut = Math.max(5, Math.floor((pOut * 0.65) / 5) * 5);
    else if (breadthFreeze) pOut = Math.min(30, Math.round((pOut * 1.3) / 5) * 5);
    return pOut;
  };
  const maxPct = Math.max(totPct, apPct).toFixed(1);
  const gateBuyable = (rawSig, rawTip, rawPos) => {
    if (!pa || !pa.blockChase) return [rawSig, rawTip, true, rawPos];
    const z = pa.z;
    return [`🟠 质地好但偏高·等绿区(${z.buy_lo.toFixed(2)}~${z.buy_hi.toFixed(2)})`, `分数与老王已达标(${finalScore}/${minTotReq})，但${pa.shortDesc}${hubNote}`, true, 0];
  };

  if (pt === "DRAGON") {
    if (r.is_quasi_dragon && !vwapHold) return reject("准龙破均", "冲板破均价", "盘中破均价，冲板失败立刻放弃");
    if (breadthFreeze) {
      if (lwRes && (hitCnt >= 3 || lights >= 6)) {
        const g = checkScoreGate(); if (g) return g;
        const p = (r.is_quasi_dragon || hubRetreat || lowHeight) ? 5 : (timePhase === "INTRADAY" ? 10 : 15);
        return [`🚀 冰点逆势龙·55格局(${p}%)`, `V12.0冰点重拳(均益+1.02%)！${hitCnt}图强龙(${lights}灯) + 老王双入(占${totPct.toFixed(1)}%)${scoreTag}｜次日冲高先卖一半，余仓守5日线与保本位吃主升浪${hubNote}${envNote}${lossWarn}${lwWarnNote}`, true, p];
      }
      return reject("冰点弱龙淘汰", "冰点慎做弱龙", "主板冰点仅认「3图/6灯+老王明暗双入」逆势真龙，防诱多核按");
    }

    if (lwRes || (lwXi && !r.is_quasi_dragon)) {
      const g = checkScoreGate(); if (g) return g;
      const mode = lwRes ? "明暗双入" : "真暗盘承接";
      let p = capPos(r.is_quasi_dragon ? 10 : Math.min(Math.max(basePos, 10), 15));
      if (lowHeight) p = 5;
      if (r.is_quasi_dragon) return [`🚀 准龙冲锋·轻试(${p}%)`, `${hitCnt}图准龙(${lights}灯) + 老王${mode}(占${totPct.toFixed(1)}%)${scoreTag}｜破均撤${hubNote}${envNote}${lossWarn}${lwWarnNote}`, true, p];
      if (timePhase === "INTRADAY" || timePhase === "TAIL_CONFIRM") return [`🚀 低位龙头·可排板(${p}%)`, `${hitCnt}图强龙(${lights}灯) + 老王${mode}(占${maxPct}%)${scoreTag}｜可排/回封跟${hubNote}${envNote}${lossWarn}${lwWarnNote}`, true, p];
      return [`🚀 低位龙头·明日接力(${p}%)`, `已封低位强板(${lights}灯) + 老王${mode}(占${maxPct}%)${scoreTag}｜平~+3%跟，次日冲+3.5%~+6.5%落袋${hubNote}${envNote}${lossWarn}`, true, p];
    }
    if (lwTrap) return reject("诱多烂板", "龙头防炸", "拉板但老王明拉暗砸，严防次日核按");
    if (lwWeakNoise || lwXi) return reject("龙资偏弱", "龙头合资不足", `资金未过龙头严选门槛(明${Math.round(mp)}/暗${Math.round(ap)}万)`);
    return reject("龙资净出", "龙头分歧", "拉板但老王双线净出，淘汰");
  }

  if (pt === "T_SWING") {
    if (lwTrap) return reject("反包诱多", "反包防派发", "回踩拉升但老王明拉暗砸，防次日低开闷杀");
    if (!lwRes && !lwXi) return reject("反包无真资", "反包缺托底", "V11.6盈利严控：强势反包必须配老王明暗双入或强暗吸，否则淘汰");
    const g = checkScoreGate(); if (g) return g;
    const mode = lwRes ? "明暗双入" : "真暗盘托底";
    const p = capPos(10);
    return gateBuyable(`🔄 T+1反包可买(${p}%)`, `强阳基因+缩量回踩 + 老王${mode}${scoreTag}｜尾盘绿区吸·次日冲+3.2%~+5.8%走${hubNote}${envNote}${lwWarnNote}`, p);
  }

  if (pt === "KW_SEED") {
    if (lwXi || lwRes) {
      const g = checkScoreGate(); if (g) return g;
      const p = capPos(10);
      return gateBuyable(`🟡 3-5日潜伏·${tag}(${p}%)`, `${hitCnt}图[${tag}] + 老王${lwRes ? "双入" : "暗吸"}(暗占${apPct.toFixed(1)}%)${scoreTag}，绿区轻仓拿3~5日等启动${hubNote}${lossWarn}${envNote}${lwWarnNote}`, p);
    }
    if (lwTrap) return reject("假底诱多", "底防诱多", "老王明拉暗砸，防二次探底");
    if (lwWeakNoise) return reject("假暗吸/量小", "底资不足", `未过双卡门槛(明${Math.round(mp)}/暗${Math.round(ap)}万)`);
    return reject("底无真资", "底待资金", "老王双线净出无吸筹，严防接飞刀");
  }

  if (pt === "SLOW_BULL") {
    if (lwTrap) return reject("慢拉暗出", "慢牛防派发", "走势看似慢牛但老王明拉暗砸，防温水煮青蛙");
    if (lwRes || lwXi) {
      const g = checkScoreGate(); if (g) return g;
      const p = capPos(Math.min(Math.max(basePos, 15), 20));
      return gateBuyable(`📈 ${tag}·波段吸(${p}%)`, `低回撤慢牛 + 老王${lwRes ? "明暗双入" : "温和暗吸"}(占${maxPct}%)${scoreTag}｜贴5/10线吸拿3~5日波段${hubNote}${envNote}${lwWarnNote}`, p);
    }
    if (lwWeakNoise) return reject("慢牛资弱", "慢牛量弱", `温和流入占比不足0.8%(明${Math.round(mp)}/暗${Math.round(ap)}万)`);
    return reject("慢牛净出", "慢牛背离", "老王双线净出，淘汰");
  }

  if ((timePhase === "INTRADAY" || timePhase === "TAIL_CONFIRM") && !vwapHold) return reject("实时破均价", "实时跌破均价", "15秒实时已跌破分时均价，严禁买进防回落");

  if (pt === "KW_START") {
    if (lwRes || lwXi) {
      const g = checkScoreGate(); if (g) return g;
      const p = capPos(hitCnt >= 3 ? 15 : 10);
      const pfx = timePhase === "INTRADAY" ? "⚡ 盘中试错" : "✅ 实操可买";
      return gateBuyable(`${pfx}·${tag}(${p}%)`, `${hitCnt}图[${tag}](免六灯) + 老王${lwRes ? "双入" : "暗吸"}(占${maxPct}%)${scoreTag}，破坑底撤${hubNote}${lossWarn}${envNote}${lwWarnNote}`, p);
    }
    if (lwTrap) return reject("底部诱多", "底启诱多", "底部拉阳但老王明拉暗砸，防一日游假启");
    if (lwWeakNoise) return reject("假暗吸/量弱", "底启资弱", `未过双卡门槛(明${Math.round(mp)}/暗${Math.round(ap)}万)`);
    return reject("假启无资", "底启无资", "老王双线净出无真金点火，淘汰");
  }

  if (lwRes) {
    const g = checkScoreGate(); if (g) return g;
    const p = capPos(Math.min(Math.max(basePos, 15), 25));
    return gateBuyable(`${timePhase === "INTRADAY" ? "⚡ 盘中试错" : "🔥 满血共振"}·${tag}(${p}%)`, `[T+1第一主力] ${hitCnt}图[${tag}](${lights}灯) + 老王明暗双入(占${totPct.toFixed(1)}%)${scoreTag}${hubNote}${lossWarn}${envNote}${lwWarnNote}`, p);
  }
  if (lwXi) {
    const g = checkScoreGate(); if (g) return g;
    const p = capPos(Math.min(Math.max(basePos, 10), 20));
    return gateBuyable(`${timePhase === "INTRADAY" ? "⚡ 盘中试错" : "✅ 暗吸共振"}·${tag}(${p}%)`, `[T+1第一主力] ${hitCnt}图[${tag}](${lights}灯) + 老王真暗吸(占${apPct.toFixed(1)}%)${scoreTag}${hubNote}${lossWarn}${envNote}${lwWarnNote}`, p);
  }
  if (lwTrap) return reject("高位诱多", "防诱多", "形态好看但老王明拉暗砸，严防追高被套");
  if (lwWeakNoise) return reject("假暗吸/量弱", "资金偏弱", `未过双卡门槛(明${Math.round(mp)}/暗${Math.round(ap)}万)`);
  return reject("资金背离", "资金背离", "技术达标但老王双线净出，淘汰");
}

function hasEngine(r, engKey) {
  const pt = normalizePoolTypeJs(r.pool_type);
  const arr = Array.isArray(r.matched_engines) ? r.matched_engines : [];
  if (engKey === "KW") return pt === "KW_RES" || pt === "KW_START" || arr.includes("KW_RES") || arr.includes("KW_START");
  return pt === engKey || arr.includes(engKey);
}
function isDragonAction(r) { return (r.signal || "").includes("🚀"); }
function isSeedAction(r) { return (r.signal || "").includes("🟡"); }
function isBuyableAction(r) {
  const s = r.signal || "";
  if (s.includes("🟡") || s.includes("🟠") || s.includes("⏳") || s.includes("❌") || s.includes("⚠️") || s.includes("🚨") || s.includes("🛑") || s.includes("📌") || s.includes("💼")) return false;
  return s.includes("🔥") || s.includes("✅") || s.includes("⚡") || s.includes("📈") || s.includes("🔄") || s.includes("🚀");
}
function isRowBuy(r) { return isBuyableAction(r); }
function isRowKick(r) { return (r.signal || "").includes("❌"); }
function isRowWait(r) { return !isRowBuy(r) && !isRowKick(r); }
function isRowFocus(r) { return (r.buy_rank >= 1 && r.buy_rank <= 3) || (r.dragon_rank >= 1 && r.dragon_rank <= 2) || (r.tswing_rank >= 1 && r.tswing_rank <= 2); }
function isRowHold(r) { return Number(r.hold_cost || 0) > 0; }

function tierGroupJs(r) {
  if (isRowBuy(r)) return 6;
  if ((r.signal || "").includes("🟠")) return 5;
  if (isSeedAction(r)) return 4;
  if ((r.signal || "").includes("📌") || (r.signal || "").includes("💼")) return 2;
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
    if (ind && !r.has_fatal_risk && Number(r.focus_score || 0) >= 54) {
      indCntMap[ind] = (indCntMap[ind] || 0) + 1;
    }
  });

  rows.forEach(r => {
    r.pool_type = normalizePoolTypeJs(r.pool_type);
    if (isRowStaleTech(r)) anyStale = true;
    const pa = evaluatePriceAction(r, ctx);
    const hf = evaluateHubFactor(r, hub);
    const ind = String(r.real_industry || "").trim();
    if (ind && (indCntMap[ind] || 0) >= 2 && hf.secStatus !== "bot") {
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
    r.buy_rank = 0; r.dragon_rank = 0; r.tswing_rank = 0;
    r._hold = evaluateHoldingAlert(r, pa);
  });

  const sortScore = (x) => {
    const base = Number(x.rank_score || 0);
    const engBonus = x.pool_type === "DRAGON" ? 5 : (x.pool_type === "KW_RES" ? 3 : 0);
    const weakPen = (x._pa && x._pa.weakMomentum) ? -8 : 0;
    const slowPen = (x.pool_type !== "DRAGON" && x.pool_type !== "SLOW_BULL" && x.pool_type !== "KW_SEED" && Number(x.hsl || 0) > 0 && Number(x.hsl || 0) < 1.5) ? -6 : 0;
    return base + engBonus + weakPen + slowPen;
  };
  rows.sort((a, b) => {
    const ta = tierGroupJs(a), tb = tierGroupJs(b);
    if (tb !== ta) return tb - ta;
    const sa = sortScore(a), sb = sortScore(b);
    if (sb !== sa) return sb - sa;
    return Number(b.focus_score || 0) - Number(a.focus_score || 0);
  });

  const mb = STATE.market_breadth || {};
  let bRank = 1, dRank = 1, tRank = 1;
  rows.forEach(r => {
    const isSlowT1 = (r.pool_type !== "DRAGON" && r.pool_type !== "SLOW_BULL" && r.pool_type !== "KW_SEED" && Number(r.hsl || 0) > 0 && Number(r.hsl || 0) < 1.2);
    const hasAnnMine = Boolean(r._annMine && r._annMine.hit);
    const techGateOk = Number(r.focus_score || 0) >= 54;
    const momGateOk = !(r._pa && r._pa.weakMomentum);
    const envGateOk = !Boolean(mb.is_diverge);
    const tswingGateOk = r.pool_type !== "T_SWING" || (Boolean(r._lwStrong) && Boolean(r._hub && r._hub.secStatus === "top"));
    const featOk = isBuyableAction(r) && envGateOk && techGateOk && momGateOk && !isSlowT1 && !hasAnnMine && tswingGateOk && (Number(r.rank_score || 0) >= FEATURED_MIN_SCORE) && (!r.is_loss) && (!r._lwExp) && (!isRowStaleTech(r)) && (!isRowIntradayBroken(r, ctx)) && !(r._hub && r._hub.hotStatus === "nuke");
    if (!featOk) return;
    if (r.pool_type === "DRAGON") { if (dRank <= 2) r.dragon_rank = dRank++; }
    else if (r.pool_type === "T_SWING") { if (tRank <= 2) r.tswing_rank = tRank++; }
    else if (bRank <= 3) { r.buy_rank = bRank++; }
  });

  if (anyStale && !STALE_WARNED) {
    STALE_WARNED = true;
    showStatus(`⚠️ 检测到已跨入新交易日（${LIVE_QUOTE_DATE}），当前四图仍为 ${STATE.tech_date || "昨日"} 数据，已自动隔离防误买。请点顶部「☁️ 四图 · 点我重算」或「🎯 全天候选股」！`, "warn");
  }
  if (!USER_CHOSE_TAB) VIEW_TAB = rows.some(isRowFocus) ? "focus" : "strict";
}

// ==================== V11.4 零噪音：老王终审后自动静默彻底删除淘汰的自动选股 ====================
async function autoPruneKickedAutoRows() {
  const rows = STATE.rows || [];
  const kicked = rows.filter(r => r.source !== "manual" && !isRowHold(r) && (isRowKick(r) || r.pool_type === "DIAG"));
  if (!kicked.length) return 0;
  const delSet = new Set(kicked.map(r => String(r.code).trim()));
  STATE.rows = rows.filter(r => !delSet.has(String(r.code).trim()));
  const cache = getLwCache();
  delSet.forEach(c => { delete cache[c]; SELECTED_CODES.delete(c); });
  saveLwCache(cache);
  if (getPat() && REPO) {
    try {
      await ghUpdateJsonWithRetry("stock_pool.json", pool => (Array.isArray(pool) ? pool.filter(x => !delSet.has(String(x.code).trim())) : []), `自动静默清理淘汰票 ${delSet.size} 只`, []);
    } catch (e) { console.log("自动清理stock_pool.json跳过:", e.message); }
  }
  return delSet.size;
}

function mergeCachedLaowangIntoState() {
  const cache = getLwCache(), holdCache = getHoldCache(), indCache = getIndCache(), annCache = getAnnCache(), rows = STATE.rows || [];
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
    const hasRowLw = (r.lw_mingpan != null && String(r.lw_mingpan).trim() !== "") || (r.lw_anpan != null && String(r.lw_anpan).trim() !== "");
    const cObj = cache[code];
    if (hasRowLw) {
      const rowTs = r.lw_ts || (cObj && cObj.ts) || "";
      if (cObj && cObj.ts && (!rowTs || cObj.ts > rowTs)) { r.lw_mingpan = cObj.mp; r.lw_anpan = cObj.ap; r.lw_ts = cObj.ts; }
      else { r.lw_ts = rowTs; cache[code] = { mp: r.lw_mingpan, ap: r.lw_anpan, ts: rowTs }; cacheChanged = true; }
      hasLwCnt++;
    } else if (cObj) { r.lw_mingpan = cObj.mp; r.lw_anpan = cObj.ap; r.lw_ts = cObj.ts || ""; hasLwCnt++; }

    const hc = holdCache[code];
    if (hc && hc.cleared) { r.hold_cost = null; r.hold_peak = null; r.hold_dd_pct = null; r.hold_date = null; }
    else if (Number(r.hold_cost || 0) > 0) {
      const mergedPeak = Math.max(Number(r.hold_peak || 0), Number(r.hold_cost), (hc && Number(hc.peak || 0)) || 0);
      const ddV = Number(r.hold_dd_pct || (hc && hc.dd) || 3.5);
      r.hold_peak = mergedPeak; r.hold_dd_pct = ddV;
      holdCache[code] = { cost: Number(r.hold_cost), peak: mergedPeak, dd: ddV, date: r.hold_date || (hc && hc.date) || "" };
      holdChanged = true;
    } else if (hc && Number(hc.cost || 0) > 0) {
      r.hold_cost = Number(hc.cost); r.hold_peak = Math.max(Number(hc.peak || 0), Number(hc.cost));
      r.hold_dd_pct = Number(hc.dd || 3.5); r.hold_date = hc.date || ""; r.source = "manual";
    }
  });
  if (cacheChanged) saveLwCache(cache);
  if (holdChanged) saveHoldCache(holdCache);
  STATE.lw_status = hasLwCnt > 0 ? `老王 ${hasLwCnt}/${rows.length}` : "待抓老王";
  recomputeAndSortAll();
}

function updateFilterHighlights() {
  const cardMap = { buy: "cardBuy", wait: "cardWait", kick: "cardKick", all: "cardAll" };
  Object.entries(cardMap).forEach(([k, id]) => { const el = document.getElementById(id); if (el) el.classList.toggle("active", VIEW_TAB === k); });
  const tabMap = { focus: "tabFocus", hold: "tabHold", strict: "tabStrict", dragon: "tabDragon", kw: "tabKw", trend: "tabTrend", tswing: "tabTswing", seed: "tabSeed", manual: "tabManual", all: "tabAll" };
  Object.entries(tabMap).forEach(([k, id]) => { const el = document.getElementById(id); if (el) el.classList.toggle("active", VIEW_TAB === k); });
}
function setViewTab(tab) { USER_CHOSE_TAB = true; VIEW_TAB = tab; updateFilterHighlights(); renderTable(); }
function getVisibleRows() {
  const rows = STATE.rows || [];
  if (VIEW_TAB === "focus") return rows.filter(isRowFocus);
  if (VIEW_TAB === "hold") return rows.filter(isRowHold);
  if (VIEW_TAB === "buy") return rows.filter(isRowBuy);
  if (VIEW_TAB === "wait") return rows.filter(isRowWait);
  if (VIEW_TAB === "kick") return rows.filter(isRowKick);
  if (VIEW_TAB === "dragon") return rows.filter(r => hasEngine(r, "DRAGON") || isDragonAction(r));
  if (VIEW_TAB === "kw") return rows.filter(r => hasEngine(r, "KW"));
  if (VIEW_TAB === "trend") return rows.filter(r => hasEngine(r, "SLOW_BULL"));
  if (VIEW_TAB === "tswing") return rows.filter(r => hasEngine(r, "T_SWING"));
  if (VIEW_TAB === "seed") return rows.filter(r => r.pool_type === "KW_SEED" || isSeedAction(r));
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
      if (resp.ok) { const c = await resp.json(); if (c && typeof c === "object") { CHARTS_MAP = c; CHARTS_LOADED = true; return CHARTS_MAP; } }
    } catch (_) {}
    if (getPat() && REPO) {
      try { const { data: chData } = await ghGetJsonFile("docs/charts.json"); if (chData && typeof chData === "object") { CHARTS_MAP = chData; CHARTS_LOADED = true; } } catch (_) {}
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

function goFetchLaowang(customCodes) {
  const rows = STATE.rows || [];
  const codes = Array.isArray(customCodes) && customCodes.length ? customCodes.map(c => String(c).trim()).filter(Boolean) : rows.map(r => String(r.code).trim()).filter(Boolean);
  if (!codes.length) return alert("当前股票池为空，请先选股或加股");
  const backUrl = location.origin + location.pathname;
  showStatus(`🚀 正在携带 ${codes.length} 只股票前往老王极速抓取明暗盘 + 行情中枢...`, false);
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
async function resolveWorkflowInfo() {
  const res = await ghReq("actions/workflows");
  const wfs = (res.workflows || []).filter(w => w.state === "active");
  if (!wfs.length) throw new Error("仓库 .github/workflows/ 下没有已启用的工作流文件");
  return wfs.find(w => (w.path || "").endsWith("/system.yml")) || wfs.find(w => /V9|V10|V11|选股|盯盘/i.test(w.name || "")) || wfs[0];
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
    let sha = null, data = defaultVal;
    try { const res = await ghGetJsonFile(filePath); sha = res.sha; data = res.data; }
    catch (e) { if (e.status !== 404) throw e; }
    const nextData = modifierFn(data);
    try { await ghPutFile(filePath, utf8ToB64(JSON.stringify(nextData, null, 2)), commitMsg, sha); return nextData; }
    catch (e) { if (e.status === 409 && attempt === 0) continue; throw e; }
  }
}
async function persistStateToGitHub() {
  if (!getPat() || !REPO) return false;
  try {
    const cleanRows = (STATE.rows || []).map(r => {
      const copy = Object.assign({}, r);
      delete copy._hold; delete copy._pa; delete copy._hub; delete copy._annMine; delete copy._lwStrong; delete copy._lwAge; delete copy._lwExp; delete copy._lwWarn;
      return copy;
    });
    await ghUpdateJsonWithRetry("docs/data.json", () => Object.assign({}, STATE, { rows: cleanRows }), "同步V11.6看板状态与行情中枢", {});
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
    const prunedCnt = await autoPruneKickedAutoRows();
    recomputeAndSortAll();
    const curRows = STATE.rows || [];
    const anyStale = curRows.some(isRowStaleTech);
    if (curRows.filter(isRowFocus).length > 0 && !anyStale) { VIEW_TAB = "focus"; USER_CHOSE_TAB = true; }
    const totalLw = curRows.filter(r => r.lw_mingpan != null || r.lw_anpan != null).length;
    const buyCnt = curRows.filter(isRowBuy).length;
    STATE.lw_status = `老王 ${totalLw}/${curRows.length}`;
    STATE.update_time = getBjPartsNow().hmStr;
    renderTable();
    const cloudSaved = await persistStateToGitHub();
    const tip = cloudSaved ? "并已同步云端与本机" : "并已保存在本机";
    const pruneTxt = prunedCnt > 0 ? ` 已自动静默删除 ${prunedCnt} 只淘汰票！` : "";
    if (anyStale) showStatus(`⚠️ 已保存 ${matched} 只老王数据（${nowFull.slice(11, 16)}）${extraHubMsg}${tip}，但四图仍为 ${STATE.tech_date} 旧数据，请点顶部「☁️ 四图 · 点我重算」！`, "warn");
    else showStatus(`✅ ${isAuto ? "老王终筛完成！" : "导入并终筛完成！"}更新 ${matched} 只（${nowFull.slice(11, 16)}）${extraHubMsg} → 合格可买/龙头/反包共 ${buyCnt} 只${tip}。${pruneTxt}`, false);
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
    const cache = getLwCache(), hCache = getHoldCache();
    delSet.forEach(c => { delete cache[c]; delete hCache[c]; SELECTED_CODES.delete(c); });
    saveLwCache(cache); saveHoldCache(hCache);
    recomputeAndSortAll(); renderTable(); closeModal("deleteModal");
    await persistStateToGitHub();
    showStatus(`✅ 已移出 ${delSet.size} 只股票并同步云端保存！`, false);
  } catch (e) { closeModal("deleteModal"); showStatus(`❌ 删除失败：${esc(explainGhError(e))}`, "err"); }
  finally { btn.disabled = false; btn.textContent = "确认删除"; PENDING_DEL_CODES = []; }
}

function buildPriceRulerHtml(s, pa) {

  const price = Number(s.price || 0), z = pa.z;
  if (!(price > 0) || !(z.stop_line > 0) || !(z.sell_hi > 0)) return "";
  const vals = [price, z.stop_line, z.buy_lo, z.buy_hi, z.sell_lo, z.sell_hi];
  const rawMin = Math.min(...vals), rawMax = Math.max(...vals);
  const span = Math.max(rawMax - rawMin, price * 0.05);
  const minP = rawMin - span * 0.12, maxP = rawMax + span * 0.12;
  const toPct = (v) => Math.max(2, Math.min(98, ((v - minP) / (maxP - minP)) * 100));

  const xStop = toPct(z.stop_line), xBuyLo = toPct(z.buy_lo), xBuyHi = toPct(z.buy_hi), xSellLo = toPct(z.sell_lo), xSellHi = toPct(z.sell_hi), xCur = toPct(price);
  const rrVal = pa.liveRR;
  const rrCls = rrVal == null ? "b-hi" : (rrVal >= RR_HIGH_GOOD ? "b-bad" : (rrVal < RR_NORMAL_OK ? "b-good" : "b-hi"));
  const rrTxt = rrVal == null ? "-" : (rrVal >= RR_HIGH_GOOD ? `${rrVal.toFixed(2)} (⚠️弱动量·禁精选)` : (rrVal < RR_NORMAL_OK ? `${rrVal.toFixed(2)} (🔥强动量·回测+0.3%)` : `${rrVal.toFixed(2)} (✅正常动量)`));
  const upTxt = pa.upsidePct !== null ? `${pa.upsidePct >= 0 ? "+" : ""}${pa.upsidePct.toFixed(1)}%` : "-";
  const dnTxt = pa.downsidePct !== null ? `-${Math.max(pa.downsidePct, 0).toFixed(1)}%` : "-";
  const resGrade = z.res_is_hard ? "·硬压" : "·软压";
  const resSrc = s.tom_res_name ? `(${esc(s.tom_res_name)}${resGrade})` : "";

  return `
    <div class="ruler-card">
      <div class="ruler-hd">
        <span>📏 四色买卖区间地图（黄点=现价 · 亮框=当前落点）</span>
        <span class="ruler-stage">${esc(pa.zoneLocTxt)} ｜ ${esc(pa.tag)}</span>
      </div>
      <div class="ruler-wrap">
        <div class="ruler-dot-lbl" style="left:${xCur}%;">现 ${price.toFixed(2)}</div>
        <div class="ruler-track">
          <div class="ruler-seg" style="left:0%;width:${xStop}%;background:rgba(239,68,68,0.65);border-radius:999px 0 0 999px;"></div>
          <div class="ruler-seg" style="left:${xBuyLo}%;width:${Math.max(2, xBuyHi - xBuyLo)}%;background:rgba(34,197,94,0.78);"></div>
          <div class="ruler-seg" style="left:${xBuyHi}%;width:${Math.max(0, xSellLo - xBuyHi)}%;background:rgba(59,130,246,0.45);"></div>
          <div class="ruler-seg" style="left:${xSellLo}%;width:${Math.max(2, xSellHi - xSellLo)}%;background:rgba(249,115,22,0.78);"></div>
          <div class="ruler-seg" style="left:${xSellHi}%;width:${Math.max(0, 100 - xSellHi)}%;background:rgba(56,189,248,0.45);border-radius:0 999px 999px 0;"></div>
          <div class="ruler-tick" style="left:${xStop}%;background:#f87171;"></div>
          <div class="ruler-tick" style="left:${xBuyHi}%;background:#4ade80;"></div>
          <div class="ruler-tick" style="left:${xSellLo}%;background:#fb923c;"></div>
          <div class="ruler-dot" style="left:${xCur}%;"></div>
        </div>
      </div>
      <div class="ruler-labels">
        <div class="rl-item ${pa.zoneLoc === 'in-stop' ? 'active-zone' : ''}">
          <div class="k">🔴 止损死线</div><div class="v b-bad">&lt; ${z.stop_line.toFixed(2)}</div><div class="d">${esc(s.def_label || "破线认错")}</div>
        </div>
        <div class="rl-item ${pa.zoneLoc === 'in-buy' ? 'active-zone' : ''}">
          <div class="k">🟢 绿买/低吸区</div><div class="v b-good">${z.buy_lo.toFixed(2)}~${z.buy_hi.toFixed(2)}</div><div class="d">T日最佳买区</div>
        </div>
        <div class="rl-item ${pa.zoneLoc === 'in-hold' ? 'active-zone' : ''}">
          <div class="k">🔵 蓝区持股/等踩</div><div class="v b-hi">${z.buy_hi.toFixed(2)}~${z.sell_lo.toFixed(2)}</div><div class="d">空仓等踩/持仓拿</div>
        </div>
        <div class="rl-item ${pa.zoneLoc === 'in-sell' ? 'active-zone' : ''}">
          <div class="k">🟠 橙区目标${resSrc}</div><div class="v b-warn">${z.sell_lo.toFixed(2)}~${z.sell_hi.toFixed(2)}</div><div class="d">T+1次日高抛走</div>
        </div>
      </div>
      <div class="ruler-kpi">
        <div class="rk-pill"><div class="k">距橙区利润空间(肉)</div><div class="v ${pa.upsidePct !== null && pa.upsidePct >= 3.5 ? 'b-good' : 'b-warn'}">${upTxt}</div></div>
        <div class="rk-pill"><div class="k">距红线止损空间(坑)</div><div class="v ${pa.downsidePct !== null && pa.downsidePct <= 4.5 ? 'b-good' : 'b-bad'}">${dnTxt}</div></div>
        <div class="rk-pill"><div class="k">动量赔率(&lt;1.20强 · ≥1.20弱)</div><div class="v ${rrCls}">${rrTxt}</div></div>
      </div>
    </div>
  `;
}

function buildManualCardHtml(s, pa) {
  const z = pa.z, pt = normalizePoolTypeJs(s.pool_type);
  const whyTxt = s.why_pick || `当前引擎：${ENGINE_CN[pt] || pt}，安全垫评级「${s.safety_grade || "中安全垫"}」`;
  const riskTxt = s.core_risk || "严守红色止损死线，不追高、不扛单；下单前核查公告雷";
  const liveVwap = Number(s.live_vwap || s.vwap || s.price || 0);
  const hw = String(s.hit_word || "").trim();
  const glossTxt = KW_GLOSSARY[hw] || "";
  const glossBanner = glossTxt ? `<div style="background:#141d2e;border:1px dashed #38bdf8;border-radius:8px;padding:7px 9px;margin-bottom:9px;font-size:12px;color:#bae6fd;line-height:1.5;">📘 <b>术语大白话：</b>${esc(glossTxt)}</div>` : "";
  const hardTip = z.hard_res ? `（硬天花板 ${z.hard_res.toFixed(2)}，距今 ${pa.hardDistPct != null ? pa.hardDistPct.toFixed(1) : "-"}%）` : "";
  const mb = STATE.market_breadth || {};
  const isMainOrCluster = Boolean(s._hub && (s._hub.secStatus === "top" || (s._hub.clusterCnt || 0) >= 2));
  const isSplit55 = (pt === "DRAGON") && (Boolean(mb.is_freeze) || isMainOrCluster);
  const sellTrackHtml = isSplit55
    ? `• <b>🟠 轨道A·55分批格局</b>：次日冲高≥+2.5%或触橙区 <b class="b-warn">${z.sell_lo.toFixed(2)}~${z.sell_hi.toFixed(2)}</b>${hardTip} <b>先卖一半锁安全垫</b><br>• <b>🔵 余仓格局/🔴 红线</b>：剩余50%防守线上移至「成本保本位与5日均线较高者」博3~5日主升；收盘破5日线或红线 <b class="b-bad">${z.stop_line.toFixed(2)}</b> 清光`
    : `• <b>🟠 轨道B·次日短跑兑现</b>：次日冲高≥+2%或入橙区 <b class="b-warn">${z.sell_lo.toFixed(2)}~${z.sell_hi.toFixed(2)}</b>${hardTip} 直接分批落袋<br>• <b>🔵 蓝区持股/🔴 红线</b>：次日盘中别被小幅深蹲洗飞，但<b>尾盘不封板或走弱必须清光（不扛第3天）</b>；破红线 <b class="b-bad">${z.stop_line.toFixed(2)}</b> 止损`;

  return `
    <div class="manual-card">
      <div class="manual-hd">
        <span>📖 V12.0 四色买卖说明书（${esc(ENGINE_CN[pt] || pt)} · ${isSplit55 ? "55分批格局轨" : "次日短跑轨"}）</span>
        <span style="font-size:11px;color:#94a3b8;">技分≥54 · 赔率&lt;1.20强动量 · ≥1.20弱动量禁精选</span>
      </div>
      ${glossBanner}
      <div class="manual-grid">
        <div class="m-sec sec-why"><div class="mt b-hi">💡 1. 为什么选它（核心依据）</div>${esc(whyTxt)}</div>
        <div class="m-sec sec-risk"><div class="mt b-bad">⚠️ 2. 先说坏话（最大风险与红线）</div>${esc(riskTxt)}</div>
      </div>
      <div class="t-grid">
        <div class="t-box t-box-pos">
          <div class="tt b-good">🟢 绿买区与仓位纪律（冰点1.3x / 暖盘1x / 分化空仓）</div>
          • <b>最佳时间</b>：${esc(z.buy_timing)}<br>
          • <b>挂单绿区</b>：<b class="b-good">${z.buy_lo.toFixed(2)} ~ ${z.buy_hi.toFixed(2)} 元</b>（建议仓位 ${s.final_pos || 0}%）${mb.is_diverge ? `<br>• <b class="b-bad">🚫 当前分化绞肉机，自动锁死绿买区禁开新仓！</b>` : (pa.blockChase ? `<br>• <b class="b-warn">当前涨急或已入橙区，切勿硬追，挂单等回踩绿区！</b>` : `<br>• 动量合格，守分时均价 <b>${liveVwap.toFixed(2)}</b> 分批低吸`)}
        </div>
        <div class="t-box t-box-rev">
          <div class="tt b-warn">${isSplit55 ? "🟠 冰点/主线龙头 · 55分批格局卖法" : "🟠 共振/暖盘短跑 · 次日见好就收"}</div>
          ${sellTrackHtml}
        </div>
      </div>
    </div>
  `;
}

function buildCockpitHtml(s, foldWasOpen=false) {
  const ctx = getLiveTimeContext();
  const pa = s._pa || evaluatePriceAction(s, ctx);
  const z = pa.z;
  const hf = s._hub || evaluateHubFactor(s, getActiveHub());
  const h = s._hold || evaluateHoldingAlert(s, pa);
  const stale = isRowStaleTech(s), broken = isRowIntradayBroken(s, ctx);
  const code = String(s.code).trim(), pt = normalizePoolTypeJs(s.pool_type);
  const price = Number(s.price || 0), isLoss = Boolean(s.is_loss), vwapHold = (s.vwap_hold !== false);
  const minTot = Number(s.min_total_score || POOL_MIN_TOTAL_SCORE[pt] || 0);
  const rankSc = Number(s.rank_score ?? s.focus_score ?? 0);
  const lwPart = parseTsParts(s.lw_ts), techPart = parseTsParts(s.tech_ts || STATE.tech_ts);
  const safetyGrade = s.safety_grade || "中安全垫";
  const liveVwap = Number(s.live_vwap || s.vwap || 0);

  const lwBtnCls = s._lwExp ? "danger" : (s._lwWarn ? "warn" : "");
  const lwBtnTxt = s._lwExp ? `🔴 老王已过期 · 点我单票复验` : (lwPart ? `⚡ 老王 ${lwPart.hmStr}(${s._lwAge != null ? s._lwAge + "分前" : "已录"}) · 点我复验` : `⚡ 尚未验老王 · 点我立刻验资`);
  const techBtnCls = stale ? "danger" : "";
  const techBtnTxt = stale ? `🔴 四图(${s.tech_date})已过期 · 点我重算` : `☁️ 四图 ${techPart ? techPart.hmStr : (STATE.update_time || "--")} · 点我重算`;

  let heroCls = "hero-wait", heroTitle = "", heroBasis = "", heroAction = "";
  if (h && h.level === "danger") {
    heroCls = "hero-danger"; heroTitle = `${h.diagTitle || h.label}`; heroBasis = h.diagAdvice || h.tip;
    heroAction = `持仓反抽不过均价 ${liveVwap > 0 ? liveVwap.toFixed(2) : "-"} 或破红线 ${z.stop_line.toFixed(2)} 立刻走；空仓严禁接刀。`;
  } else if (h && h.level === "profit") {
    heroCls = "hero-warn"; heroTitle = `${h.diagTitle || h.label}`; heroBasis = h.diagAdvice || h.tip;
    heroAction = h.label.includes("磨人") ? `趁反抽均价 ${liveVwap > 0 ? liveVwap.toFixed(2) : "-"} 或平盘果断换强票，不耗时间成本。` : `趁早盘/盘中冲高直接止盈兑现，剩仓守回撤线 ${h.trailPrice.toFixed(2)}。`;
  } else if (stale || s._lwExp) {
    heroCls = "hero-warn"; heroTitle = stale ? "⏳ 昨日四图已过期 · 禁止按旧图下单" : "⏳ 老王暗盘已过期 · 禁止按旧资金下单";
    heroBasis = stale ? `今日行情日期 ${LIVE_QUOTE_DATE}，当前四图仍为 ${s.tech_date || STATE.tech_date}` : `老王上次刷新已超 ${s._lwAge} 交易分钟，资金可能变脸`;
    heroAction = `先点上方「${stale ? "☁️ 四图重算" : "⚡ 单票复验"}」刷新后再按绿区执行。`;
  } else if (pa.liveFuse || broken || s.has_fatal_risk) {
    heroCls = "hero-danger"; heroTitle = pa.liveFuse ? `🚨 15秒实时熔断 · ${pa.tag}` : (broken ? "⚠️ 盘中大回撤 · 旧买点失效" : "🛑 触发风控排雷 · 严禁买入");
    heroBasis = pa.liveFuse ? pa.fuseReason : (broken ? `现价 ${price.toFixed(2)} 较重算价 ${s.tech_close} 明显回落` : (s.signal_tip || "触发日线硬排雷"));
    heroAction = `空仓坚决不买；持仓破均价 ${liveVwap > 0 ? liveVwap.toFixed(2) : "-"} 或红线 ${z.stop_line.toFixed(2)} 立刻止损。`;
  } else if (pt === "DRAGON" && isBuyableAction(s)) {
    heroCls = "hero-dragon"; heroTitle = `${s.signal}`; heroBasis = s.signal_tip;
    heroAction = s.is_quasi_dragon ? `仅限轻仓试错，封不住或破均价 ${liveVwap.toFixed(2)} 立刻弃。` : `平~+3%承接强可轻跟，高开>6%坚决放弃，次日冲+3.5%~+6.5%阶梯落袋。`;
  } else if ((s.signal || "").includes("🟠")) {
    heroCls = "hero-warn"; heroTitle = `🟠 好票但此刻偏高 · 等回踩绿区 ${z.buy_lo.toFixed(2)}~${z.buy_hi.toFixed(2)}`;
    heroBasis = `质地+老王已达标(总分${rankSc}/${minTot})，但${pa.shortDesc}`;
    heroAction = `空仓现在别追，挂单等回踩绿区 ${z.buy_lo.toFixed(2)}~${z.buy_hi.toFixed(2)} 再买；有仓等冲橙区 ${z.sell_lo.toFixed(2)} 落袋。`;
  } else if (pt === "T_SWING" && isBuyableAction(s)) {
    heroCls = "hero-tswing"; heroTitle = `${s.signal}`; heroBasis = s.signal_tip;
    heroAction = `绿区 ${z.buy_lo.toFixed(2)}~${z.buy_hi.toFixed(2)} 尾盘低吸，明天冲入橙区 ${z.sell_lo.toFixed(2)}~${z.sell_hi.toFixed(2)} 直接高抛走人，破 ${z.stop_line.toFixed(2)} 认错。`;
  } else if (isBuyableAction(s)) {
    heroCls = "hero-buy"; heroTitle = `${s.signal}`; heroBasis = `${s.signal_tip}｜${pa.zoneLocTxt} · 实时赔率 ${pa.liveRR ?? "-"}`;
    heroAction = `绿区 ${z.buy_lo.toFixed(2)}~${z.buy_hi.toFixed(2)} 尾盘/回踩吸，冲入橙区 ${z.sell_lo.toFixed(2)} 直接止盈，破红线 ${z.stop_line.toFixed(2)} 认错。`;
  } else if (isSeedAction(s)) {
    heroCls = "hero-warn"; heroTitle = `${s.signal}`; heroBasis = s.signal_tip;
    heroAction = `仅限轻仓在绿区 ${z.buy_lo.toFixed(2)}~${z.buy_hi.toFixed(2)} 拿3~5日潜伏，有效跌破坑底 ${z.stop_line.toFixed(2)} 立刻认错。`;
  } else if ((s.signal || "").includes("⏳")) {
    heroCls = "hero-wait"; heroTitle = "⏳ 技术分已过门槛 · 差最后一步「老王验资」";
    heroBasis = `${ENGINE_CN[pt] || ""}技术分 ${s.focus_score ?? 0} 达标，需确认老王明暗盘无诱多派发`;
    heroAction = `点击上方「⚡ 立刻验资」核实真金白银后再按绿区下单。`;
  } else {
    heroCls = isRowKick(s) ? "hero-danger" : "hero-wait";
    heroTitle = isRowKick(s) ? `${s.signal}` : (h ? `${h.diagTitle}` : "👀 未过四核门槛 · 区间体检");
    heroBasis = h ? h.diagAdvice : (s.signal_tip || s.blocked_reason || "未满足当前引擎分数门槛");
    heroAction = h ? `按红线 ${z.stop_line.toFixed(2)} 与橙区 ${z.sell_lo.toFixed(2)} 执行纪律。` : `空仓管住手不硬上，可参考下方四色区间观察。`;
  }

  let actionCardHtml = "";
  if (h) {
    const actCls = h.level === "danger" ? "hold-danger" : (h.level === "profit" ? "hold-profit" : "");
    const isBeActive = h.peakPnl >= 5.0, isTrailActive = h.peakPnl >= 4.0;
    const effFloor = pa.state === "BREAKOUT_VALID" ? Math.max(z.sell_hi, isBeActive ? h.cost : z.stop_line) : (isBeActive ? h.cost : (z.stop_line > 0 ? z.stop_line : h.cost * 0.95));
    actionCardHtml = `
      <div class="act-card ${actCls}">
        <div class="act-hd">
          <span>💼 持仓四态诊断 ｜ ${esc(h.diagTitle || h.label)} ｜ 成本 ${h.cost.toFixed(2)} (<b class="${h.pnl >= 0 ? 'b-bad' : 'b-good'}">${h.pnl >= 0 ? '+' : ''}${h.pnl.toFixed(2)}%</b>)</span>
          <button class="btn-mini btn-hold has-pos" onclick="openHoldModal('${esc(code)}')">改成本/清仓</button>
        </div>
        <ul class="act-steps">
          <li><b>当下诊断：</b>${esc(h.diagAdvice || h.tip)}</li>
          <li><b>防守底线与回撤（-${h.ddLimit}%）：</b>底线 <b class="b-bad">${effFloor.toFixed(2)}</b>${isBeActive ? "（已保本）" : ""} ｜ 最高 <b>${h.peak.toFixed(2)}</b>，${isTrailActive ? `回撤线 <b class="b-warn">${h.trailPrice.toFixed(2)}</b>（已回撤 ${h.ddFromPeak.toFixed(1)}%）` : `浮盈超 +4%（<b>${(h.cost * 1.04).toFixed(2)}</b>）激活`}</li>
        </ul>
        <div class="cond-box">
          <b>📲 券商条件单直抄（配合 hold_monitor.py 钉钉双保险）：</b>
          止损单跌破 <b class="b-bad">${effFloor.toFixed(2)}</b> 卖出 ｜ 止盈/回落单${isTrailActive ? `破 <b class="b-warn">${h.trailPrice.toFixed(2)}</b>` : `冲到橙区 <b>${z.sell_lo.toFixed(2)}</b> 分批落袋`}
        </div>
      </div>
    `;
  } else {
    actionCardHtml = `
      <div class="act-card">
        <div class="act-hd">
          <span>📲 手机通达信分时主图直抄参数（压 / 吸 / 止）</span>
          <button class="btn-mini btn-hold" onclick="openHoldModal('${esc(code)}')">已买入？记入持仓</button>
        </div>
        <ul class="act-steps">
          <li><b>分时填参：</b>压力=<b class="b-warn">${z.sell_lo.toFixed(2)}</b> ｜ 低吸=<b class="b-good">${((z.buy_lo + z.buy_hi) / 2).toFixed(2)}</b> ｜ 止损=<b class="b-bad">${z.stop_line.toFixed(2)}</b></li>
        </ul>
      </div>
    `;
  }

  const rawAmt = Number(s.raw_amt_wan || s.amt_wan || 0);
  const mpW = parseToWan(s.lw_mingpan), apW = parseToWan(s.lw_anpan);
  const hasLw = !isNaN(mpW) || !isNaN(apW);
  const mp = hasLw ? (isNaN(mpW) ? 0 : mpW) : 0, ap = hasLw ? (isNaN(apW) ? 0 : apW) : 0, tot = mp + ap;
  const apPct = rawAmt > 0 ? (ap / rawAmt * 100) : 0, totPct = rawAmt > 0 ? (tot / rawAmt * 100) : 0;
  let lwBadge = "待抓取", lwShort = "点上方「⚡ 立刻验资」核实真金白银";
  if (hasLw) {
    if (mp > 0 && ap > 0) { lwBadge = `<span class="b-good">明暗双入(占${totPct.toFixed(1)}%)</span>`; lwShort = "主力真金做多，资金质量过关。"; }
    else if (ap > 0 && mp <= 0) { lwBadge = tot >= 0 ? `<span class="b-good">真明砸暗吸(${apPct.toFixed(1)}%)</span>` : `<span class="b-hi">暗盘承接(${apPct.toFixed(1)}%)</span>`; lwShort = "明盘洗盘、暗盘吃货承接。"; }
    else if (mp > 0 && ap < 0) { lwBadge = `<span class="b-bad">明拉暗砸陷阱！</span>`; lwShort = "明盘诱多、暗盘偷偷派发，坚决不碰！"; }
    else { lwBadge = `<span class="b-bad">双线净流出</span>`; lwShort = "大资金持续流出，谨慎观望。"; }
  }

  const realInd = s.real_industry || "识别中...";
  const hubDeltaTxt = hf.delta > 0 ? `<span class="b-good">中枢加分 +${hf.delta}</span>` : (hf.delta < 0 ? `<span class="b-bad">中枢扣分 ${hf.delta}</span>` : "中性 0分");
  const hubSubTxt = hf.desc ? esc(hf.desc) : (getActiveHub() ? "所属行业未进入今日前8主线或倒数5失血，按个股资金与形态决策。" : "去老王行情页同步中枢后，自动判定主线/失血/美股/热榜。");

  let engCardTitle = "🔬 引擎专属硬指标", engCardMain = "", engCardSub = "";
  if (pt === "SLOW_BULL") {
    engCardTitle = "📈 慢牛专属（3-5日波段）";
    engCardMain = `趋势R² <b class="b-good">${s.r2_20 ?? "-"}</b> ｜ 20日最大回撤 <b class="b-hi">${s.max_dd_20 ?? "-"}%</b>`;
    engCardSub = `涨跌量比 <b>${s.up_dn_vol20 ?? "-"}</b> ｜ 60日成本比 <b>${s.cost_ratio ?? "-"}</b>`;
  } else if (pt === "T_SWING") {
    engCardTitle = "🔄 T+1强势反包专属";
    engCardMain = `形态 <b class="b-good">${esc(s.hit_charts || "缩量回踩")}</b> ｜ 中位振 <b class="b-hi">${s.med_amp10 ?? "-"}%</b>`;
    engCardSub = `底峰托底 <b>${s.bot_support ?? "-"}%</b> ｜ V11.6须配老王暗盘托底+主线前8`;
  } else {
    engCardTitle = "⚡ 共振与龙头硬指标";
    engCardMain = `命中 <b>${esc(s.hit_charts || "-")}</b> ｜ <b>${s.lights ?? "-"} / 6 灯</b>`;
    engCardSub = `独立超额 <b>${fmtSigned(s.alpha_id, "%")}</b> ｜ VCP VCR <b>${s.vcr ?? "-"}</b> · ER <b>${fmtSigned(s.er10)}</b>`;
  }

  const peTxt = s.pe_ttm != null ? (Number(s.pe_ttm) < 0 ? `<span class="b-bad">亏损(${s.pe_ttm})</span>` : `${s.pe_ttm}`) : "-";
  const pbTxt = s.pb != null && Number(s.pb) > 0 ? `${s.pb}` : "-";
  const lossWarnHtml = isLoss ? `<div class="intel-alert">🚨 <b>基本面红灯：该股为业绩亏损股（PE=${s.pe_ttm}），已扣分并禁止进入今日精选！</b></div>` : "";
  const annWarnHtml = (s._annMine && s._annMine.hit) ? `<div class="intel-alert">💣 <b>近15天公告自动扫雷命中【${esc(s._annMine.kw)}】（${esc(s._annMine.date || "近期")}）：</b>${esc(s._annMine.title)}（已强制禁入今日精选！）</div>` : "";
  const hubWarnHtml = (hf.secStatus === "bot" || hf.hotStatus === "nuke" || hf.hotStatus === "overhot")
    ? `<div class="intel-alert">📡 <b>老王中枢风控提示：</b>${esc(hf.desc)}（已自动扣分 ${hf.delta}）</div>` : "";
  const emNoticeUrl = `https://data.eastmoney.com/notices/stock/${code}.html`;
  const cninfoUrl = `https://www.cninfo.com.cn/new/fulltextSearch?notautosubmit=&keyWord=${code}`;
  const gubaUrl = `https://guba.eastmoney.com/list,${code}.html`;

  return `
    ${annWarnHtml}
    ${lossWarnHtml}
    ${hubWarnHtml}
    <div class="cs-fresh-row">
      <button class="cs-fr-btn" onclick="refreshLiveQuotes(true)">🟢 现价 ${LAST_LIVE_TIME} · 刷新</button>
      <button class="cs-fr-btn ${techBtnCls}" onclick="closeChartModal();triggerCloudWatch('watch_only','正在重算监控池四图与四色区间...')">${techBtnTxt}</button>
      <button class="cs-fr-btn ${lwBtnCls}" onclick="goFetchLaowang(['${esc(code)}'])">${lwBtnTxt}</button>
    </div>

    <div class="hero-box ${heroCls}">
      <div class="hero-top">
        <div class="hero-badge">${heroTitle}</div>
        <div class="hero-meta">${esc(ENGINE_CN[pt] || pt)} · 总分 ${rankSc}${minTot > 0 ? "/线" + minTot : ""} · ${esc(safetyGrade)}</div>
      </div>
      <div class="hero-tri">
        <div class="hero-tri-row"><b>【依据】</b>${heroBasis}</div>
        <div class="hero-tri-row"><b>【动作】</b>${heroAction}</div>
      </div>
    </div>

    ${buildPriceRulerHtml(s, pa)}
    ${buildManualCardHtml(s, pa)}
    ${actionCardHtml}

    <div class="intel-grid">
      <div class="ig-card">
        <div class="ig-t"><span>📡 老王中枢 · 主线/美股/热榜</span><span>${hubDeltaTxt}</span></div>
        <div class="ig-main">真实行业：<b>${esc(realInd)}</b></div>
        <div class="ig-sub">${hubSubTxt}</div>
      </div>
      <div class="ig-card">
        <div class="ig-t"><span>💰 老王真金底牌</span><span>${lwBadge}</span></div>
        <div class="ig-main">明盘 ${fmtWanOrYi(s.lw_mingpan)} ｜ 暗盘 ${fmtWanOrYi(s.lw_anpan)}</div>
        <div class="ig-sub">${lwShort}</div>
      </div>
      <div class="ig-card">
        <div class="ig-t"><span>${engCardTitle}</span><span>技${s.focus_score ?? 0}/65</span></div>
        <div class="ig-main">${engCardMain}</div>
        <div class="ig-sub">${engCardSub}</div>
      </div>
      <div class="ig-card">
        <div class="ig-t"><span>🛡️ 安全垫 · 筹码 · 均价</span><span>${esc(safetyGrade)}</span></div>
        <div class="ig-main">PE ${peTxt}/PB <b>${pbTxt}</b> ｜ 底峰 <b>${s.bot_support ?? "-"}%</b></div>
        <div class="ig-sub">分时均价 <b>${liveVwap > 0 ? liveVwap.toFixed(2) : "-"}</b>（${vwapHold ? "<span class='b-good'>站均线上</span>" : "<span class='b-bad'>压均线下</span>"}）· 60日涨 <b>${s.gain60 ?? "-"}%</b></div>
      </div>
    </div>

    <details id="csFoldDetail" class="fold-box" ${foldWasOpen ? "open" : ""}>
      <summary><span>🕵️ 展开官方公告直达 &amp; 四图原文指令</span><span style="font-size:11px;color:#64748b;">点击展开/收起 ▾</span></summary>
      <div class="fold-body">
        <div style="margin-bottom:8px;">
          <b>图1主图：</b>${esc(s.c1_cmd || "-")}<br>
          <b>图2资金：</b>${esc(s.c2_bot || "-")}<br>
          <b>图3六灯：</b>${esc(s.c3_bot || "-")}<br>
          <b>图4区间：</b>${esc(s.c4_top || "-")}
        </div>
        <div style="padding-top:8px;border-top:1px dashed #24324a;">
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

function disposeCharts() { ACTIVE_CHARTS.forEach(c => { try { c.dispose(); } catch (_) {} }); ACTIVE_CHARTS = []; }
function closeChartModal() { OPEN_CHART_CODE = null; disposeCharts(); document.getElementById("chartModal").classList.remove("show"); }
function switchModalTab(tab) { MODAL_TAB = tab; if (OPEN_CHART_CODE) openStockModal(OPEN_CHART_CODE, tab); }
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
  const priceEl = document.getElementById("csLivePrice");
  if (priceEl) { priceEl.style.color = pct >= 0 ? "#ff453a" : "#30d158"; priceEl.textContent = `${Number(s.price || 0).toFixed(2)} (${pct >= 0 ? "+" : ""}${pct.toFixed(2)}%)`; }
  if (MODAL_TAB === "brief") {
    const bc = document.getElementById("csBriefContainer");
    if (bc) { bc.innerHTML = buildCockpitHtml(s, foldWasOpen); if (modalEl) modalEl.scrollTop = prevScroll; }
  } else if (MODAL_TAB === "charts" && ACTIVE_CHARTS[0] && CHARTS_MAP[OPEN_CHART_CODE]) {
    try { ACTIVE_CHARTS[0].setOption({ series: [{ name: "K线", data: CHARTS_MAP[OPEN_CHART_CODE].ohlc }] }); } catch (_) {}
  }
}

async function openStockModal(code, tab="brief") {
  const cStr = String(code).trim();
  const s = (STATE.rows || []).find(x => String(x.code).trim() === cStr);
  if (!s) return;
  OPEN_CHART_CODE = cStr; MODAL_TAB = tab;

  const pct = Number(s.change_pct || 0), pctColor = pct >= 0 ? "#ff453a" : "#30d158";
  const topMark = s.buy_rank ? ` 🥇精选${s.buy_rank}` : (s.dragon_rank ? ` 🚀龙${s.dragon_rank}` : (s.tswing_rank ? ` 🔄反包${s.tswing_rank}` : ""));
  const indTxt = s.real_industry ? ` ｜ ${esc(s.real_industry)}` : "";
  const headHtml = `
    <div class="cs-head">
      <div>
        <div class="cs-title">${esc(s.code)} ${esc(s.name)}${topMark} <span id="csLivePrice" style="color:${pctColor};margin-left:6px;">${Number(s.price||0).toFixed(2)} (${pct>=0?'+':''}${pct.toFixed(2)}%)</span></div>
        <div class="cs-sub">${esc(s.v98_tag || "")}${indTxt} ｜ ${s.mv || "-"}亿 ｜ 图日 ${esc(s.tech_date || STATE.tech_date || "-")}</div>
      </div>
      <button class="cs-close" onclick="closeChartModal()">关闭 ✕</button>
    </div>
    <div class="m-tabs">
      <button class="m-tab ${tab === 'brief' ? 'active' : ''}" onclick="switchModalTab('brief')">🧠 T+1四色说明书</button>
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
    <div class="pane-box"><div class="pane-txt" style="color:#ffd60a"><b>图1·V11.6融通主图：</b>${esc(s.c1_cmd || "-")}</div><div id="ch1" class="c-main"></div></div>
    <div class="pane-box"><div class="pane-txt" style="color:#ff8a80"><b>图2·真量资庄控：</b>${esc(s.c2_top || "-")}（筹峰${s.scr ?? "-"} · 底峰${s.bot_support ?? "-"}%）</div><div id="ch2" class="c-sub"></div><div class="pane-bot" style="color:#ffd60a">${esc(s.c2_bot || "-")}</div></div>
    <div class="pane-box"><div class="pane-txt" style="color:#ff8a80"><b>图3·六灯体检：</b>${esc(s.c3_top || "-")}</div><div id="ch3" class="c-lights"></div><div class="pane-bot" style="color:#ffd60a">${esc(s.c3_bot || "-")}</div></div>
    <div class="pane-box"><div class="pane-txt" style="color:#ffd60a"><b>图4·V11.6四核雷达：</b>${esc(s.c4_top || "-")} <span style="color:#c084fc;">[紫线=ER · 金点=VCP]</span></div><div id="ch4" class="c-rad"></div><div class="pane-bot" style="color:#64d2ff">${esc(s.c4_bot || "-")}</div></div>
  `;
  document.getElementById("chartModal").classList.add("show");
  if (!chartData) { document.getElementById("ch1").innerHTML = '<div style="padding:30px;text-align:center;color:#94a3b8;">该股票暂无四图历史包，请点顶部「🔄 刷新四图」或「☁️ 云端重算」</div>'; return; }
  if (typeof echarts === "undefined") { document.getElementById("ch1").innerHTML = '<div style="padding:30px;text-align:center;color:#f87171;">图表库加载中，请稍等2秒后重开</div>'; return; }

  setTimeout(() => {
    disposeCharts();
    const d = chartData, grid = { left: 44, right: 10, top: 14, bottom: 20 };
    const c1 = echarts.init(document.getElementById("ch1"));
    c1.setOption({
      backgroundColor: "#0b0e14", animation: false, grid, tooltip: { trigger: "axis", axisPointer: { type: "cross" } },
      xAxis: { type: "category", data: d.dates, axisLabel: { color: "#6e7681", fontSize: 10 } },
      yAxis: { scale: true, splitLine: { lineStyle: { color: "#1b2230" } }, axisLabel: { color: "#6e7681", fontSize: 10 } },
      series: [
        { name: "K线", type: "candlestick", data: d.ohlc, itemStyle: { color: "#ff3b30", color0: "#00c853", borderColor: "#ff3b30", borderColor0: "#00c853" },
          markPoint: { symbol: "circle", symbolSize: 1, data: (d.c1_marks || []).map(m => ({ coord: [m[0], m[1]], value: m[2], label: { show: true, formatter: m[2], color: m[3], fontSize: 11, fontWeight: "bold", position: m[4] === "low" ? "bottom" : "top" } })) } },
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
        { name: "资金流", type: "bar", data: d.c2_bars, markPoint: { symbol: "circle", symbolSize: 1, data: (d.c2_marks || []).map(m => ({ coord: [m[0], m[1]], label: { show: true, formatter: m[2], color: m[3], fontSize: 11, fontWeight: "bold" } })) } },
        { name: "资金均", type: "line", data: d.c2_ma, showSymbol: false, lineStyle: { width: 1, type: "dashed", color: "#9ca3af" } }
      ]
    });
    const c3 = echarts.init(document.getElementById("ch3"));
    const lNames = ["6拐点","5动能","4承接","3量能","2多空","1大势"], lCells = [];
    for (let r = 0; r < 6; r++) for (let x = 0; x < d.dates.length; x++) lCells.push({ value: [x, r, 1], itemStyle: { color: d.l_rows[5 - r][x], borderColor: "#0b0e14", borderWidth: 1 } });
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
    if (Array.isArray(d.c4_er) && d.c4_er.length) c4Series.push({ name: "有符号ER", type: "line", data: d.c4_er, showSymbol: false, smooth: true, lineStyle: { width: 1.6, color: "#a855f7", opacity: 0.9 }, markLine: { silent: true, symbol: "none", lineStyle: { color: "#334155", type: "dashed" }, data: [{ yAxis: 0 }] } });
    c4.setOption({ backgroundColor: "#0b0e14", animation: false, grid, tooltip: { trigger: "axis" }, xAxis: { type: "category", data: d.dates, axisLabel: { color: "#6e7681", fontSize: 10 } }, yAxis: { min: -7, max: 7, splitLine: { lineStyle: { color: "#1b2230" } }, axisLabel: { show: false } }, series: c4Series });
    ACTIVE_CHARTS = [c1, c2, c3, c4];
    echarts.connect(ACTIVE_CHARTS);
  }, 60);
}

function getPrefix(code) { return (code.startsWith("6") || code.startsWith("9")) ? "sh" : ((code.startsWith("0") || code.startsWith("3")) ? "sz" : "bj"); }

function renderTable() {
  const allRows = STATE.rows || [];
  let buyCnt = 0, waitCnt = 0, kickCnt = 0, strictCnt = 0, manualCnt = 0, dragonCnt = 0, kwCnt = 0, trendCnt = 0, tswingCnt = 0, seedCnt = 0, focusCnt = 0, holdCnt = 0;
  const urgentAlarms = [];

  allRows.forEach(r => {
    if (r.lw_keep === true) strictCnt++;
    if (r.source === "manual") manualCnt++;
    if (hasEngine(r, "DRAGON") || isDragonAction(r)) dragonCnt++;
    if (hasEngine(r, "KW")) kwCnt++;
    if (hasEngine(r, "SLOW_BULL")) trendCnt++;
    if (hasEngine(r, "T_SWING")) tswingCnt++;
    if (r.pool_type === "KW_SEED" || isSeedAction(r)) seedCnt++;
    if (isRowFocus(r)) focusCnt++;
    if (isRowHold(r)) {
      holdCnt++;
      if (r._hold && (r._hold.level === "danger" || r._hold.level === "profit")) urgentAlarms.push(`${r.name}(${r.code})：${r._hold.label}（盈亏 ${r._hold.pnl >= 0 ? "+" : ""}${r._hold.pnl.toFixed(1)}%）`);
    }
    if (isRowBuy(r)) buyCnt++; else if (isRowKick(r)) kickCnt++; else waitCnt++;
  });

  const alarmEl = document.getElementById("holdAlarmBar");
  if (urgentAlarms.length) { alarmEl.innerHTML = `🔔 <b>持仓卖出/四态实时报警：</b><br>` + urgentAlarms.map(x => `• ${esc(x)}`).join("<br>"); alarmEl.className = "hold-alarm show"; }
  else alarmEl.className = "hold-alarm";

  const visRows = getVisibleRows();
  const htmlList = visRows.map(r => {
    const codeStr = String(r.code).trim(), pt = normalizePoolTypeJs(r.pool_type), sig = r.signal || "❌ 踢出·未过验证";
    let rowCls = "row-normal";
    if (sig.includes("🚀")) rowCls = "row-dragon";
    else if (sig.includes("🔄")) rowCls = "row-tswing";
    else if (sig.includes("🔥") || sig.includes("✅") || sig.includes("⚡") || sig.includes("📈")) rowCls = "row-green";
    else if (sig.includes("🟠")) rowCls = "row-orange";
    else if (sig.includes("🟡")) rowCls = "row-yellow";
    else if (sig.includes("⏳") || sig.includes("🔍") || sig.includes("⚠️") || sig.includes("🔔")) rowCls = "row-blue";
    else if (sig.includes("📌") || sig.includes("💼")) rowCls = "row-manual";
    else if (sig.includes("❌") || sig.includes("🚨")) rowCls = "row-red";

    const chg = Number(r.change_pct || 0), chgCls = chg > 0 ? "up" : (chg < 0 ? "down" : "");
    const srcTag = isRowHold(r) ? "💼持仓" : (r.source === "manual" ? "📌手动" : ("🤖" + String(r.added_date || "").slice(5)));
    const indLabel = r.real_industry || (r.peer_name || r.hy_name || "宽基").replace("(精准)", "");

    let rankBadge = "";
    if (r.buy_rank) rankBadge = `<span class="top-pill">🥇精选${r.buy_rank}</span>`;
    else if (r.dragon_rank) rankBadge = `<span class="dragon-pill">🚀龙${r.dragon_rank}</span>`;
    else if (r.tswing_rank) rankBadge = `<span class="top-pill">🔄反包${r.tswing_rank}</span>`;

    let safeBadge = r.safety_grade === "厚安全垫" ? '<span class="safe-pill">厚垫</span>' : (r.safety_grade === "中安全垫" ? '<span class="safe-pill mid">中垫</span>' : (r.safety_grade === "偏薄防回撤" ? '<span class="safe-pill thin">偏薄</span>' : ""));
    let holdBadge = r._hold ? `<span class="hold-pill ${r._hold.level === 'danger' ? 'danger' : (r._hold.level === 'profit' ? 'profit' : '')}">${esc(r._hold.label)}</span>` : "";
    const lossBadge = r.is_loss ? '<span class="loss-pill">亏</span>' : "";
    const hubBadges = (r._hub && Array.isArray(r._hub.badges))
      ? r._hub.badges.map(b => `<span class="hub-pill ${esc(b.cls)}">${esc(b.txt)}</span>`).join("")
      : "";

    const engTags = (Array.isArray(r.matched_engines) && r.matched_engines.length ? r.matched_engines : [pt]).map(ek => {
      const cls = ek === "DRAGON" ? "dragon" : (ek === "SLOW_BULL" ? "sb" : (ek === "T_SWING" ? "ts" : "kw"));
      return `<span class="eng-mini ${cls}">${esc(ENGINE_CN[ek] || ek)}</span>`;
    }).join("");

    const pa = r._pa || evaluatePriceAction(r, getLiveTimeContext()), z = pa.z;
    const liveRR = pa.liveRR != null ? pa.liveRR : (r.rr != null ? Number(r.rr) : null);
    const rrStyle = liveRR == null ? "" : (liveRR >= RR_HIGH_GOOD ? "color:#dc2626;font-weight:700;" : (liveRR < RR_NORMAL_OK ? "color:#15803d;font-weight:700;" : "color:#0284c7;font-weight:700;"));

    const minTot = Number(r.min_total_score || POOL_MIN_TOTAL_SCORE[pt] || 0), rkSc = Number(r.rank_score ?? r.focus_score ?? 0);
    const hubD = (r._hub && r._hub.delta) ? (r._hub.delta > 0 ? `+中${r._hub.delta}` : `中${r._hub.delta}`) : "";
    const scoreCell = `<span class="score-pill${(minTot > 0 && rkSc < minTot) ? " low" : ""}">${rkSc}</span><span class="sub">技${r.focus_score ?? 0}${hubD}${minTot > 0 ? "/线" + minTot : ""}</span>`;
    const v98Cell = `<div>${engTags}</div><span class="sub">${esc(indLabel)} · ${esc(srcTag)}</span>`;
    const priceCell = `<b>${Number(r.price || 0).toFixed(2)}</b><span class="sub ${chgCls}">${chg >= 0 ? "+" : ""}${chg.toFixed(2)}%</span>`;

    const hslVal = Number(r.hsl || 0);
    const slowTag = (hslVal > 0 && hslVal < 1.5 && pt !== "SLOW_BULL" && pt !== "KW_SEED") ? `<span style="color:#b45309;font-size:10px;">(慢)</span>` : "";
    const rrLine = (pt === "DRAGON" && (r.is_zt || chg >= 9.75))
      ? `<span class="sub" style="color:#be123c;font-weight:700;">次日+3.5~6.5%</span>`
      : `<span class="sub" style="${rrStyle}">赔率 ${liveRR != null ? liveRR.toFixed(2) : "-"}</span>`;
    const turnCell = `${hslVal.toFixed(1)}%${slowTag}${rrLine}`;

    const lwPart = parseTsParts(r.lw_ts);
    let lwAgeHtml = `<span class="lw-age warn" onclick="goFetchLaowang(['${esc(codeStr)}'])">⚡ 点我验资</span>`;
    if (r.lw_mingpan != null || r.lw_anpan != null) {
      if (r._lwExp) lwAgeHtml = `<span class="lw-age exp" onclick="goFetchLaowang(['${esc(codeStr)}'])">⏳ ${r._lwAge >= 9999 ? "跨日过期" : "超" + r._lwAge + "分"}·复验</span>`;
      else if (r._lwWarn) lwAgeHtml = `<span class="lw-age warn" onclick="goFetchLaowang(['${esc(codeStr)}'])">⏳ ${lwPart ? lwPart.hmStr : ""}(${r._lwAge}分)·复验</span>`;
      else lwAgeHtml = `<span class="lw-age ok" onclick="goFetchLaowang(['${esc(codeStr)}'])">✓ ${lwPart ? lwPart.hmStr : ""} ${(r._lwAge != null && getLiveTimeContext().isLive) ? r._lwAge + "分前" : "新鲜"}</span>`;
    }

    const specLine = pt === "SLOW_BULL"
      ? `R²=${r.r2_20 ?? "-"} · 回撤${r.max_dd_20 ?? "-"}% · 3-5日`
      : (pt === "T_SWING"
        ? `${r.hit_charts || "缩量回踩"} · 中位振${r.med_amp10 ?? "-"}%`
        : `${r.lights ?? "-"}灯 · 独超${fmtSigned(r.alpha_id, "%")} · 底峰${r.bot_support ?? "-"}%`);

    const locCell = `<span class="z-loc ${pa.zoneLoc}">${esc(pa.zoneLocTxt)}</span><span class="sub">${esc(specLine)}</span>`;
    const buyZoneCell = `<span class="z-pill z-buy">${z.buy_lo.toFixed(2)}~${z.buy_hi.toFixed(2)}</span><span class="sub">${pt === "T_SWING" ? "缩量反包绿区" : (pt === "DRAGON" ? "低位接力区" : (pt === "SLOW_BULL" ? "3-5日贴线吸" : "T日绿区低吸"))}</span>`;
    const sellZoneCell = `<span class="z-pill z-sell">${z.sell_lo.toFixed(2)}~${z.sell_hi.toFixed(2)}</span><span class="z-stop">🔴 止 ${z.stop_line.toFixed(2)}</span>`;

    return `<tr class="${rowCls}" data-code="${esc(codeStr)}">
      <td>
        <div class="stk-cell">
          <input type="checkbox" class="stk-chk row-chk" ${SELECTED_CODES.has(codeStr) ? "checked" : ""} onchange="toggleRowSelect('${esc(codeStr)}', this.checked)">
          <div class="stk-link" onclick="openBriefModal('${esc(codeStr)}')">
            <span class="name">${esc(r.name)}${lossBadge}${safeBadge}${rankBadge}${hubBadges}${holdBadge}</span>
            <span class="code">${esc(codeStr)} · ${r.lights ?? "-"}灯 · 250分位${r.pos_250 ?? "-"}%</span>
          </div>
        </div>
      </td>
      <td>${scoreCell}</td>
      <td>${v98Cell}</td>
      <td>${priceCell}</td>
      <td>${turnCell}</td>
      <td>${fmtWanOrYi(r.lw_mingpan)}</td>
      <td>${fmtWanOrYi(r.lw_anpan)}<br>${lwAgeHtml}</td>
      <td><span class="badge">${esc(sig)}</span><span class="sub">${esc(r._hold ? (r._hold.diagAdvice || r._hold.tip) : (r.signal_tip || ""))}</span></td>
      <td style="text-align:left;">${locCell}</td>
      <td>${buyZoneCell}</td>
      <td>${sellZoneCell}</td>
      <td>
        <button class="btn-mini btn-brief" onclick="openBriefModal('${esc(codeStr)}')">📖说明书</button>
        <button class="btn-mini btn-chart" onclick="openFourCharts('${esc(codeStr)}')">📊四图</button>
        <button class="${isRowHold(r) ? 'btn-mini btn-hold has-pos' : 'btn-mini btn-hold'}" onclick="openHoldModal('${esc(codeStr)}')">💼持仓</button>
        <button class="btn-mini btn-del" onclick="openSingleDeleteModal('${esc(codeStr)}','${esc(r.name)}')">删</button>
      </td>
    </tr>`;
  });

  const emptyMap = {
    focus: "尚无满足「≥66分 + 非亏损 + 无公告雷 + 老王新鲜 + 实时风控合格」的今日精选",
    hold: "尚未录入持仓股（在行尾点「💼持仓」录入成本与回撤线）",
    buy: "当前暂无【现价赔率+分数合格】的可买票",
    wait: "当前没有【偏高/潜伏/观察】股票",
    kick: "当前没有待清理淘汰票（老王终审后已自动静默删除）",
    dragon: "当前监控池中没有【低位龙头】",
    kw: "当前监控池中没有【关键词共振】标的",
    trend: "当前监控池中没有【稳健慢牛(3-5日)】",
    tswing: "当前监控池中没有【T+1强势反包】标的",
    seed: "当前监控池中没有【圆弧大底(3-5日)】潜伏票",
    manual: "当前还没有手动添加的自选股",
    strict: "当前无留池标的",
    all: "当前股票池为空",
  };
  document.getElementById("tbody").innerHTML = htmlList.length ? htmlList.join("") : `<tr><td colspan="12" style="padding:24px;color:#64748b;">${emptyMap[VIEW_TAB] || emptyMap.all}</td></tr>`;
  document.getElementById("cntBuy").textContent = buyCnt;
  document.getElementById("cntWait").textContent = waitCnt;
  document.getElementById("cntKick").textContent = kickCnt;
  document.getElementById("cntTotal").textContent = allRows.length;
  document.getElementById("tCntFocus").textContent = focusCnt;
  document.getElementById("tCntHold").textContent = holdCnt;
  document.getElementById("tCntStrict").textContent = strictCnt;
  document.getElementById("tCntDragon").textContent = dragonCnt;
  document.getElementById("tCntKw").textContent = kwCnt;
  document.getElementById("tCntTrend").textContent = trendCnt;
  document.getElementById("tCntTswing").textContent = tswingCnt;
  document.getElementById("tCntSeed").textContent = seedCnt;
  document.getElementById("tCntManual").textContent = manualCnt;
  document.getElementById("tCntAll").textContent = allRows.length;

  const phaseLabelMap = { CALL_AUCTION: "9:25集合竞价(防核按)", EARLY_BAN: "9:30早盘异动(限5%试)", INTRADAY: "盘中参考(限半仓)", TAIL_CONFIRM: "尾盘确认(守均价)", AFTER_HOURS: "盘后预案" };
  const staleTag = (LIVE_QUOTE_DATE && STATE.tech_date && LIVE_QUOTE_DATE > STATE.tech_date) ? ` ⚠️图旧(${STATE.tech_date})` : "";
  const shDisp = LIVE_MKT.shClose != null ? `${LIVE_MKT.shClose.toFixed(2)} (${LIVE_MKT.shPct >= 0 ? "+" : ""}${LIVE_MKT.shPct.toFixed(2)}%)` : `${STATE.sh_close || "--"} (${STATE.sh_pct || "--"}%)`;
  const z1000Disp = LIVE_MKT.zz1000Pct != null ? ` ｜ 中证1000 ${LIVE_MKT.zz1000Pct >= 0 ? "+" : ""}${LIVE_MKT.zz1000Pct.toFixed(2)}%` : "";
  document.getElementById("metaLine").textContent = `上证 ${shDisp}${z1000Disp} ｜ ${phaseLabelMap[STATE.time_phase] || "盘后预案"}${staleTag} ｜ 精准对标 ${STATE.hy_cover || "--"} ｜ ${STATE.lw_status || "待抓老王"}`;
  renderFreshnessBar(); renderBreadthBar(); renderHubBar(); renderAuctionBar(); updateFilterHighlights(); updateSelectUI();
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
  const rows = STATE.rows || [];
  const syms = ["sh000001", "sz399006", "sh000852"].concat(rows.map(r => getPrefix(r.code) + r.code));
  const old = document.getElementById("qqQuoteScript"); if (old) old.remove();
  const sc = document.createElement("script");
  sc.id = "qqQuoteScript"; sc.charset = "gbk";
  sc.src = "https://qt.gtimg.cn/q=" + syms.join(",") + "&_=" + Date.now();
  sc.onload = () => {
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
    if (manual || !isAnyInputModalOpen()) { renderTable(); updateOpenModalLiveDom(); }
    if (manual) showStatus(`✅ 实时行情、竞价与中枢已强刷（${updated}只 · ${LAST_LIVE_TIME}）`, false);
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
    if (AUTO_LIVE && !document.hidden && !isAnyInputModalOpen()) refreshLiveQuotes(false);
    else if (!isAnyInputModalOpen()) renderFreshnessBar();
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
      STALE_WARNED = false; mergeCachedLaowangIntoState(); renderTable(); refreshLiveQuotes(false);
      fetchIndustriesForPool(); fetchAnnouncementsForPool();
    }
    CHARTS_LOADED = false; ensureChartsLoaded(true);
  } catch (e) { console.log("同步data.json跳过:", e.message); }
}

async function triggerCloudWatch(runMode, tipMsg, extraInputs={}) {
  if (!requirePat()) return false;
  const b1 = document.getElementById("btnRefreshFund"), b2 = document.getElementById("btnScreen");
  if (b1) b1.disabled = true; if (b2) b2.disabled = true;
  CLOUD_RUNNING_MODE = runMode; CLOUD_START_MS = Date.now(); renderFreshnessBar();
  showStatus("🚀 " + tipMsg, false);
  try {
    const startTs = Date.now(), wf = await resolveWorkflowInfo(), wfId = wf.id;
    const baseInputs = Object.assign({ run_mode: runMode }, extraInputs);
    try {
      await ghReq(`actions/workflows/${wfId}/dispatches`, "POST", { ref: "main", inputs: baseInputs });
    } catch (e) {
      if (e.status === 422) {
        const legacyInputs = {
          run_mode: runMode,
          pick_3_active: extraInputs.pick_3_active || "true",
          pick_2_active: extraInputs.pick_2_active || "true",
          pick_3_di: extraInputs.pick_3_di || "true",
          pick_2_di: extraInputs.pick_2_di || "true",
          clear_old_auto: extraInputs.clear_old_auto || "true",
        };
        try { await ghReq(`actions/workflows/${wfId}/dispatches`, "POST", { ref: "main", inputs: runMode === "screen_and_watch" ? legacyInputs : { run_mode: runMode } }); }
        catch (e2) { if (e2.status === 422) await ghReq(`actions/workflows/${wfId}/dispatches`, "POST", { ref: "main" }); else throw e2; }
      } else throw e;
    }

    let done = false, isSuccess = false;
    for (let i = 0; i < 75; i++) {
      await new Promise(r => setTimeout(r, 4000));
      renderFreshnessBar();
      const runs = await ghReq(`actions/workflows/${wfId}/runs?per_page=1`);
      const run = (runs.workflow_runs || [])[0];
      if (!run || new Date(run.created_at).getTime() < startTs - 15000) continue;
      const sec = Math.round((Date.now() - startTs) / 1000);
      if (run.status === "completed") {
        done = true;
        if (run.conclusion === "success") {
          USER_CHOSE_TAB = false; CLOUD_RUNNING_MODE = "";
          await syncLatestDataFromGh();
          showStatus(`✅ 云端 V11.6 四核引擎完成（耗时 ${sec} 秒），已同步至 ${getBjPartsNow().hmStr} 最新四色区间与广度！`, false);
          isSuccess = true;
        } else showStatus(`⚠️ 云端任务失败（${run.conclusion}），请查看 GitHub Actions 日志。`, "err");
        break;
      } else showStatus(`⏳ ${tipMsg}（已用 ${sec} 秒，状态：${run.status}｜完成后自动刷新页面）`, false);
    }
    if (!done) showStatus("⏳ 云端仍在运行，稍后点「🔄 刷新四图(免遥控)」即可看到最新结果。", false);
    return isSuccess;
  } catch (e) { showStatus("❌ 遥控触发失败：" + esc(explainGhError(e)), "err"); return false; }
  finally { CLOUD_RUNNING_MODE = ""; renderFreshnessBar(); if (b1) b1.disabled = false; if (b2) b2.disabled = false; }
}

function openScreenModal() { if (requirePat()) openModal("screenModal"); }
async function submitRunScreener() {
  const ctx = getLiveTimeContext();
  if (ctx.timePhase === "CALL_AUCTION") { closeModal("screenModal"); return showStatus("🔔 当前为 9:25-9:29 集合竞价期，请等 9:30 开盘走稳（建议 9:35 后）再点「🎯 全天候选股」。", "warn"); }
  const inputs = {
    use_keyword: document.getElementById("chkEngKw").checked ? "true" : "false",
    use_dragon: document.getElementById("chkEngDragon").checked ? "true" : "false",
    use_slow_bull: document.getElementById("chkEngSlowBull").checked ? "true" : "false",
    use_tswing: document.getElementById("chkEngTswing").checked ? "true" : "false",
    pick_3_active: document.getElementById("chk3Act").checked ? "true" : "false",
    pick_2_active: document.getElementById("chk2Act").checked ? "true" : "false",
    pick_3_di: document.getElementById("chk3Di").checked ? "true" : "false",
    pick_2_di: document.getElementById("chk2Di").checked ? "true" : "false",
    clear_old_auto: document.getElementById("chkClearOldAuto").checked ? "true" : "false",
  };
  if (inputs.use_keyword === "false" && inputs.use_dragon === "false" && inputs.use_slow_bull === "false" && inputs.use_tswing === "false") return alert("请至少勾选 1 套选股引擎");
  closeModal("screenModal");
  await triggerCloudWatch("screen_and_watch", "正在运行 V11.6 四核独立选股（共振·龙头·强势反包·稳健慢牛，约 75 秒）...", inputs);
}

function resolveNameByQt(code) {
  return new Promise(resolve => {
    const sym = getPrefix(code) + code, sc = document.createElement("script");
    sc.charset = "gbk"; sc.src = "https://qt.gtimg.cn/q=" + sym + "&_=" + Date.now();
    const timer = setTimeout(() => { sc.remove(); resolve(code); }, 3000);
    sc.onload = () => { clearTimeout(timer); const p = (window["v_" + sym] || "").split("~"); sc.remove(); resolve((p.length > 2 && p[1]) ? p[1] : code); };
    sc.onerror = () => { clearTimeout(timer); sc.remove(); resolve(code); };
    document.body.appendChild(sc);
  });
}
function resolveStockBySmartbox(keyword) {
  return new Promise(resolve => {
    const kw = keyword.trim(); if (!kw) return resolve(null);
    const old = document.getElementById("qqSmartScript"); if (old) old.remove();
    window.v_hint = "";
    const sc = document.createElement("script");
    sc.id = "qqSmartScript"; sc.src = "https://smartbox.gtimg.cn/s3/?v=2&q=" + encodeURIComponent(kw) + "&t=gp&_=" + Date.now();
    const timer = setTimeout(() => finish(), 4000);
    async function finish() {
      clearTimeout(timer);
      const raw = String(window.v_hint || "");
      if (raw && raw !== "N") {
        const items = raw.split("^").map(x => x.split("~")).filter(p => p.length >= 3 && (p[0] === "sh" || p[0] === "sz") && /^\d{6}$/.test(p[1]));
        if (items.length) { const exact = items.find(p => p[1] === kw || p[2] === kw) || items[0]; return resolve({ code: exact[1], name: exact[2] }); }
      }
      if (/^(60|00)\d{4}$/.test(kw)) return resolve({ code: kw, name: await resolveNameByQt(kw) });
      resolve(null);
    }
    sc.onload = finish; sc.onerror = finish;
    document.body.appendChild(sc);
  });
}

function openAddModal() {
  if (requirePat()) {
    document.getElementById("addInput").value = "";
    openModal("addModal");
    setTimeout(() => { const el = document.getElementById("addInput"); if (el) el.focus(); }, 120);
  }
}
async function submitAddStocks() {
  const raw = document.getElementById("addInput").value.trim(), group = "手动自选", autoLw = document.getElementById("chkAutoLwAfterAdd").checked;
  if (!raw) return alert("请输入股票名称或代码");
  const btn = document.getElementById("btnDoAdd"); btn.disabled = true; btn.textContent = "识别中...";
  try {
    const tokens = raw.split(/[\s,，、;；\n]+/).filter(Boolean), resolved = [], failed = [];
    for (const t of tokens) { const item = await resolveStockBySmartbox(t); if (item) resolved.push(item); else failed.push(t); }
    if (!resolved.length) return alert("未能识别有效主板 A 股：" + failed.join("、"));
    closeModal("addModal");
    showStatus(`正在加入 ${resolved.map(x => x.name + "(" + x.code + ")").join("、")}（设为手动自选·永不自动踢）...`, false);
    const today = getBjPartsNow().dateStr, addedCodes = [], upgradedManual = [];
    await ghUpdateJsonWithRetry("stock_pool.json", pool => {
      const list = Array.isArray(pool) ? pool : [], byCode = {};
      list.forEach(x => { byCode[String(x.code).trim()] = x; });
      for (const s of resolved) {
        if (!byCode[s.code]) { list.unshift({ code: s.code, name: s.name, group, source: "manual", added_date: today }); byCode[s.code] = list[0]; addedCodes.push(s.code); }
        else if (byCode[s.code].source !== "manual") { byCode[s.code].source = "manual"; byCode[s.code].group = group; upgradedManual.push(s.code); }
      }
      return list;
    }, `网页批量新增手动自选 ${resolved.length} 只`, []);
    const targetCodes = addedCodes.concat(upgradedManual);
    if (targetCodes.length > 0) {
      const ok = await triggerCloudWatch("watch_only", `已加入/保护 ${targetCodes.length} 只手动自选${failed.length ? `（未识别：${failed.join("、")}）` : ""}，正在算四图与四色区间...`);
      if (ok && autoLw) { showStatus(`✅ 四图已算完！即将自动跳去老王补抓这 ${targetCodes.length} 只新股暗盘...`, false); setTimeout(() => goFetchLaowang(targetCodes), 800); }
    } else showStatus("所选股票已在你的手动自选池中，无需重复添加。", false);
  } catch (e) { showStatus("❌ 新增股票失败：" + esc(explainGhError(e)), "err"); }
  finally { btn.disabled = false; btn.textContent = "识别并加入"; }
}

function triggerFilePick() { if (requirePat()) { document.getElementById("ocrFileInput").value = ""; document.getElementById("ocrFileInput").click(); } }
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
async function handleOcrFile(ev) {
  const file = ev.target.files && ev.target.files[0]; if (!file) return;
  showStatus("📷 正在压缩并上传截图到云端 OCR 识别...", false);
  try {
    await ghPutFile(`ocr_inbox/img_${Date.now()}.jpg`, await compressImageToB64(file), "上传截图进行OCR识股");
    await triggerCloudWatch("ocr_and_watch", "截图已上传，云端正在 OCR 识别股票并算四图与区间（约 45 秒）...");
  } catch (e) { showStatus("❌ 截图上传失败：" + esc(explainGhError(e)), "err"); }
}

window.addEventListener("resize", () => ACTIVE_CHARTS.forEach(c => { try { c.resize(); } catch (_) {} }));

(async () => {
  updateBindBtn();
  mergeCachedLaowangIntoState();
  renderTable();
  refreshLiveQuotes(false);
  startLiveLoop();
  setTimeout(() => { ensureChartsLoaded(false); fetchIndustriesForPool(); fetchAnnouncementsForPool(); }, 350);
  await syncLatestDataFromGh();
  await receiveLaowangFromHash();
})();
</script>
</body>
</html>
"""

# === V11.6 第二段结束，紧接着下面粘贴第三段 ===
FATAL_RISK_CODES = {1, 2, 3, 4, 5, 6, 7, 8, 13, 14, 26}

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
    if not os.path.exists(DATA_OUT):
        return {}, "", None, None, {}
    try:
        with open(DATA_OUT, "r", encoding="utf-8") as f:
            prev = json.load(f)

        prev_ind_map = {}
        for r in prev.get("rows", []):
            code = str(r.get("code", "")).strip()
            ind = str(r.get("real_industry") or "").strip()
            if code and ind:
                prev_ind_map[code] = ind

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
        if prev.get("trade_date") == trade_date:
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

        return prev_lw, prev_scan_ts, prev_breadth, prev_lw_hub, prev_ind_map
    except Exception:
        return {}, "", None, None, {}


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
    pt = str(res.get("pool_type") or res.get("pool") or "DIAG")
    if pt in ("DRAGON", "KW_RES", "KW_START", "KW_SEED", "SLOW_BULL", "T_SWING", "DIAG"):
        return pt
    if pt in ("DRAGON_BOARD", "QUASI_BOARD"):
        return "DRAGON"
    if pt in ("RIGHT", "MID_START"):
        return "KW_RES"
    if pt == "BOTTOM_START":
        return "KW_START"
    if pt in ("BOTTOM_SEED", "DI"):
        return "KW_SEED"
    if pt == "TREND_BULL":
        return "SLOW_BULL"
    return "DIAG"


def merge_screener_into_pool(pool, screen_items, trade_date, clear_old_auto=False):
    if clear_old_auto:
        pool = [x for x in pool if x.get("source") == "manual" or v98.to_float(x.get("hold_cost"), 0.0) > 0]

    by_code = {str(x.get("code", "")).strip(): x for x in pool}
    new_add = []
    grp_map = {
        "DRAGON": "V11低位龙头",
        "KW_RES": "V11右侧共振",
        "KW_START": "V11底启破翻",
        "KW_SEED": "V11圆弧大底",
        "SLOW_BULL": "V11慢牛波段",
        "T_SWING": "V11强势反包",
    }

    for s in screen_items:
        code = str(s["code"]).strip()
        pt = normalize_pool_type(s)
        grp = grp_map.get(pt, "V11精选")
        if code in by_code:
            item = by_code[code]
            if item.get("added_date") != trade_date:
                item["hit_times"] = int(item.get("hit_times", 1)) + 1
                item["added_date"] = trade_date
            item["v98_tag"] = s.get("v98_tag", "")
            item["def_price"] = s.get("price_stop") or s.get("tom_def")
            item["res_price"] = s.get("price_sell") or s.get("tom_res")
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
                "def_price": s.get("price_stop") or s.get("tom_def"),
                "res_price": s.get("price_sell") or s.get("tom_res"),
            }
            new_add.append(entry)
            by_code[code] = entry

    merged = new_add + pool
    save_pool(merged)
    return merged


def is_buyable_action(row) -> bool:
    s = str(row.get("signal") or "")
    if any(k in s for k in ("🟡", "🟠", "⏳", "❌", "⚠️", "🚨", "🛑", "📌", "💼")):
        return False
    return any(k in s for k in ("🔥", "✅", "⚡", "📈", "🔄", "🚀"))


def is_seed_action(row) -> bool:
    return "🟡" in str(row.get("signal") or "")


def tier_group_py(row) -> int:
    s = str(row.get("signal") or "")
    if is_buyable_action(row):
        return 6
    if "🟠" in s:
        return 5
    if is_seed_action(row):
        return 4
    if ("📌" in s) or ("💼" in s):
        return 2
    if any(k in s for k in ("⏳", "🔍", "⚠️", "🔔", "🚨")):
        return 3
    return 1


def _pick_by_engine_quotas(active_list, di_list):
    quotas = [
        ("KW", 8),
        ("DRAGON", 5),
        ("T_SWING", 3),
        ("SLOW_BULL", 4),
    ]
    picked = []
    seen = set()

    def _add_items(items, limit):
        cnt = 0
        for x in items:
            code = str(x["code"]).strip()
            if code in seen:
                continue
            seen.add(code)
            picked.append(x)
            cnt += 1
            if cnt >= limit:
                break
        return cnt

    kw_cands = sorted(
        [x for x in active_list if x.get("pool") in ("KW_RES", "KW_START") or "KW_RES" in (x.get("matched_engines") or []) or "KW_START" in (x.get("matched_engines") or [])],
        key=lambda x: (1 if x.get("pool") == "KW_RES" else 0, max((x.get("engine_scores") or {}).get("KW_RES", 0), (x.get("engine_scores") or {}).get("KW_START", 0), x.get("focus_score") or 0), x.get("alpha_id") or 0),
        reverse=True,
    )
    dragon_cands = sorted(
        [x for x in active_list if "DRAGON" in (x.get("matched_engines") or [x.get("pool")])],
        key=lambda x: ((x.get("engine_scores") or {}).get("DRAGON", x.get("focus_score") or 0), x.get("alpha_id") or 0),
        reverse=True,
    )
    ts_cands = sorted(
        [x for x in active_list if "T_SWING" in (x.get("matched_engines") or [x.get("pool")])],
        key=lambda x: ((x.get("engine_scores") or {}).get("T_SWING", x.get("focus_score") or 0), x.get("bot_support") or 0, x.get("alpha_id") or 0),
        reverse=True,
    )
    sb_cands = sorted(
        [x for x in active_list if "SLOW_BULL" in (x.get("matched_engines") or [x.get("pool")])],
        key=lambda x: ((x.get("engine_scores") or {}).get("SLOW_BULL", x.get("focus_score") or 0), -(x.get("max_dd_20") or 20)),
        reverse=True,
    )

    c_k = _add_items(kw_cands, quotas[0][1])
    c_d = _add_items(dragon_cands, quotas[1][1])
    c_t = _add_items(ts_cands, quotas[2][1])
    c_s = _add_items(sb_cands, quotas[3][1])
    di_limit = 4 if (v98.env_flag("PICK_3_DI", False) or v98.env_flag("PICK_2_DI", False)) else 0
    c_di = _add_items(di_list, di_limit)
    return picked, (c_d, c_k, c_s, c_t, c_di)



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
    print(f"✅ 已静默生成 V11.6 零噪音满血驾驶舱 {HTML_OUT}、{DATA_OUT} 与轻量包 {CHARTS_OUT}（选股不发钉钉）", flush=True)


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
    prev_lw, scan_ts, market_breadth, prev_lw_hub, prev_ind_map = load_prev_state(trade_date)

    engine_flags = (
        v98.env_flag("USE_KEYWORD", True),
        v98.env_flag("USE_DRAGON", True),
        v98.env_flag("USE_SLOW_BULL", False),
        v98.env_flag("USE_TSWING", False),
    )


    pool = load_pool()
    precomputed = {}

    do_screen = (RUN_MODE == "screen_and_watch") or (EVENT_NAME == "schedule")
    if do_screen:
        active_list, di_list, stat = v98.run_full_screener(
            idx_map, stock_to_hy, is_live_intraday, from_open, engine_flags=engine_flags
        )
        if stat.get("market_breadth"):
            market_breadth = stat["market_breadth"]
        if stat.get("scan_ts"):
            scan_ts = stat["scan_ts"]
        if stat.get("auction_skip"):
            print("9:25-9:29集合竞价跳过全市场扫股（保留原池，已执行持仓低开核按体检）", flush=True)
        else:
            picked, (c_d, c_k, c_s, c_t, c_di) = _pick_by_engine_quotas(active_list, di_list)
            for s in picked:
                precomputed[s["code"]] = s
            pool = merge_screener_into_pool(pool, picked, trade_date, clear_old_auto=CLEAR_OLD_AUTO)
            print(
                f"V11.6四核分额入池完成：右侧共振 {c_k} 只 / 低位龙头 {c_d} 只 / 强势反包 {c_t} 只 / 慢牛波段 {c_s} 只 / 圆弧大底 {c_di} 只",
                flush=True,
            )

    if ocr_info:
        ocr_added = "、".join(ocr_info.get("added", [])) or "无"
        print(f"截图识股新入池：{ocr_added}", flush=True)

    if not pool:
        render_outputs({
            "update_time": now_str,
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
        print(f"使用 V11.6 core_v98 计算池内 {len(need_calc)} 只股票四核评分与四色区间...", flush=True)
        with ThreadPoolExecutor(max_workers=8) as ex:
            futs = [
                ex.submit(
                    v98.analyze_stock_v98, q, idx_map, stock_to_hy,
                    is_live_intraday, from_open, True, None, market_breadth, (True, True, True, True)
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
            is_quasi_dragon = bool(res.get("is_quasi_dragon", False))
            r_tech_date = res.get("tech_date") or trade_date
            r_tech_ts = res.get("tech_ts") or now_full_ts
            r_tech_close = res.get("tech_close") if res.get("tech_close") is not None else res.get("close")
            z_obj = res.get("zones") or {}

            lw_ts_eff = lw_ts if is_live_intraday else (lw_ts if (lw_ts and lw_ts[:10] < trade_date) else "")
            sig, sig_tip, lw_keep, final_pos = v98.combine_v98_and_laowang(
                pt, hit_word, hit_cnt, lights, pos_pct, has_risk, blocked_reason,
                mp_w, ap_w, is_manual=is_manual, raw_amt_wan=raw_amt_wan,
                time_phase=r_phase, vol_ratio=r_ratio, vwap_hold=vwap_hold,
                is_stale_tech=False, is_intraday_broken=False,
                focus_score=focus_sc, lw_ts=lw_ts_eff, is_loss=is_loss,
                market_breadth=market_breadth, is_holding=is_holding,
                is_quasi_dragon=is_quasi_dragon, now_bj=now_bj,
            )

            base_rank_sc = v98.calc_final_rank_score(focus_sc, mp_w, ap_w, raw_amt_wan, pool_type=pt)
            hub_delta, is_hot_nuke = calc_hub_delta_py(
                code, real_ind, prev_lw_hub,
                gain60=res.get("gain60"), pos_250=res.get("pos_250"), pct=res.get("pct"),
            )
            rank_sc = int(min(max(base_rank_sc + hub_delta, 0), 100))

            rows.append({
                "code": code, "name": res["name"], "group": item.get("group", "观察"),
                "source": "manual" if is_manual else "auto", "real_industry": real_ind,
                "hold_cost": hold_cost_val, "hold_peak": hold_peak_val, "hold_dd_pct": hold_dd_val, "hold_date": hold_date_val,
                "added_date": item.get("added_date", trade_date), "tech_date": r_tech_date, "tech_ts": r_tech_ts, "tech_close": r_tech_close,
                "day_open": day_open_val, "day_high": day_high_val, "day_low": day_low_val, "hit_times": int(item.get("hit_times", 1)),
                "pool_type": pt, "matched_engines": res.get("matched_engines") or ([pt] if pt != "DIAG" else []),
                "engine_scores": res.get("engine_scores") or {}, "v98_tag": res.get("v98_tag", ""),
                "hit_cnt": hit_cnt, "hit_word": hit_word, "hit_charts": res.get("hit_charts", "单票全检"),
                "hy_name": res.get("hy_name", "精准宽基"), "peer_name": res.get("peer_name", res.get("hy_name", "精准宽基")),
                "hy_ok": bool(res.get("hy_ok", False)), "hy_is_proxy": False,
                "is_zt": bool(res.get("is_zt", False)), "is_quasi_dragon": is_quasi_dragon, "is_loss": is_loss,
                "is_low_val": bool(res.get("is_low_val", False)), "pe_ttm": res.get("pe_ttm"), "pb": res.get("pb"),
                "safety_grade": res.get("safety_grade", "中安全垫"), "wyckoff_spring": bool(res.get("wyckoff_spring", False)),
                "round_bot_ok": bool(res.get("round_bot_ok", False)), "data_src": res.get("data_src", data_src_label),
                "time_phase": r_phase, "vol_ratio": r_ratio, "vwap": res.get("vwap"), "live_vwap": res.get("vwap"), "vwap_hold": vwap_hold,
                "focus_score": focus_sc, "min_tech_score": int(res.get("min_tech_score") or 0),
                "min_total_score": int(res.get("min_total_score") or v98.POOL_MIN_TOTAL_SCORE.get(pt, 0)),
                "rank_score": rank_sc, "hub_nuke": is_hot_nuke, "buy_rank": 0, "dragon_rank": 0, "tswing_rank": 0,
                "mv": res.get("mv"), "price": res.get("close"), "change_pct": res.get("pct"), "hsl": res.get("turn"),
                "raw_amt_wan": raw_amt_wan, "amt_wan": raw_amt_wan, "winner": res.get("winner"), "scr": res.get("scr"),
                "bot_support": res.get("bot_support"), "lights": lights, "rr": res.get("rr"),
                "hard_res": res.get("hard_res", z_obj.get("hard_res")), "res_is_hard": bool(res.get("res_is_hard", z_obj.get("res_is_hard", False))),
                "hard_dist_pct": res.get("hard_dist_pct", z_obj.get("hard_dist_pct")), "alpha_id": res.get("alpha_id"),
                "down_res": res.get("down_res"), "beta20": res.get("beta20"), "down_beta20": res.get("down_beta20"),
                "r2_20": res.get("r2_20"), "max_dd_20": res.get("max_dd_20"), "up_dn_vol20": res.get("up_dn_vol20"),
                "pos_250": res.get("pos_250"), "ma_glue": res.get("ma_glue"), "cost_ratio": res.get("cost_ratio"),
                "avg_amp10": res.get("avg_amp10"), "med_amp10": res.get("med_amp10"), "t_days10": res.get("t_days10"),
                "reversion10": res.get("reversion10"), "box_amp20": res.get("box_amp20"), "box_pos20": res.get("box_pos20"),
                "vcr": res.get("vcr"), "er10": res.get("er10"), "vcp_coil": bool(res.get("vcp_coil", False)),
                "vcp_tight": bool(res.get("vcp_tight", False)), "vol_dry": bool(res.get("vol_dry", False)),
                "alpha_hy": res.get("alpha_hy"), "rs_pan": res.get("rs_pan"), "rs_hy": res.get("rs_hy"), "gain60": res.get("gain60"),
                "status_code": sc, "pos_pct": pos_pct, "final_pos": final_pos, "zones": z_obj,
                "why_pick": res.get("why_pick", ""), "core_risk": res.get("core_risk", ""),
                "price_xi": res.get("price_xi"), "price_bo": res.get("price_bo"), "price_sell": res.get("price_sell"), "price_stop": res.get("price_stop"),
                "today_res": res.get("today_res"), "tom_def": res.get("tom_def"), "def_label": res.get("def_label", "防守止损"),
                "tom_res": res.get("tom_res"), "tom_res_name": res.get("tom_res_name", "压"),
                "c1_cmd": res.get("c1_cmd", "-"), "c2_top": res.get("c2_top", "-"), "c2_bot": res.get("c2_bot", "-"),
                "c3_top": res.get("c3_top", "-"), "c3_bot": res.get("c3_bot", "-"), "c4_top": res.get("c4_top", "-"), "c4_bot": res.get("c4_bot", "-"),
                "has_fatal_risk": has_risk, "blocked_reason": blocked_reason,
                "lw_mingpan": lw_mp, "lw_anpan": lw_ap, "lw_ts": lw_ts,
                "signal": sig, "signal_tip": sig_tip, "lw_keep": lw_keep,
            })
        else:
            chg = ((rt["close"] - rt["prev_close"]) / rt["prev_close"] * 100.0) if rt["prev_close"] > 0 else 0.0
            fb_sig = ("💼 持仓守护·数据不足" if is_holding else "📌 自选保留·数据不足") if is_manual else "❌ 踢出·未过验证"
            fb_tip = "持仓/自选不自动踢｜K线不足60日或非主板" if is_manual else "K线不足60日或非主板"
            raw_amt = round(rt["amount"] / 10000.0, 1)
            cp = round(rt["close"], 2)
            rows.append({
                "code": code, "name": rt["name"] or item.get("name", code), "group": item.get("group", "观察"),
                "source": "manual" if is_manual else "auto", "real_industry": real_ind,
                "hold_cost": hold_cost_val, "hold_peak": hold_peak_val, "hold_dd_pct": hold_dd_val, "hold_date": hold_date_val,
                "added_date": item.get("added_date", trade_date), "tech_date": trade_date, "tech_ts": now_full_ts, "tech_close": cp,
                "day_open": day_open_val, "day_high": day_high_val, "day_low": day_low_val, "hit_times": int(item.get("hit_times", 1)),
                "pool_type": "DIAG", "matched_engines": [], "engine_scores": {}, "v98_tag": "次新/非主板",
                "hit_cnt": 0, "hit_word": "", "hit_charts": "基础行情", "hy_name": "缺失", "peer_name": "缺失", "hy_ok": False, "hy_is_proxy": False,
                "is_zt": False, "is_quasi_dragon": False, "is_loss": bool(rt.get("is_loss", False)), "is_low_val": bool(rt.get("is_low_val", False)),
                "pe_ttm": rt.get("pe_ttm"), "pb": rt.get("pb"), "safety_grade": "待评估", "wyckoff_spring": False, "round_bot_ok": False,
                "data_src": "基础快照", "time_phase": time_phase, "vol_ratio": vol_ratio, "vwap": cp, "live_vwap": cp, "vwap_hold": True,
                "focus_score": 0, "min_tech_score": 0, "min_total_score": 0, "rank_score": 0, "hub_nuke": False,
                "buy_rank": 0, "dragon_rank": 0, "tswing_rank": 0, "mv": round(rt["float_mv"], 0), "price": cp,
                "change_pct": round(chg, 2), "hsl": round(rt["turnover"], 1), "raw_amt_wan": raw_amt, "amt_wan": raw_amt,
                "winner": None, "scr": None, "bot_support": None, "lights": 0, "rr": None, "hard_res": None, "res_is_hard": False, "hard_dist_pct": 99.0,
                "alpha_id": None, "down_res": None, "beta20": None, "down_beta20": None, "r2_20": None, "max_dd_20": None, "up_dn_vol20": None,
                "pos_250": None, "ma_glue": None, "cost_ratio": None, "avg_amp10": None, "med_amp10": None, "t_days10": None, "reversion10": None,
                "box_amp20": None, "box_pos20": None, "vcr": None, "er10": None, "vcp_coil": False, "vcp_tight": False, "vol_dry": False,
                "alpha_hy": None, "rs_pan": None, "rs_hy": None, "gain60": None, "status_code": 0, "pos_pct": 0, "final_pos": 0,
                "zones": {
                    "stop_line": round(cp * 0.95, 2), "buy_lo": round(cp * 0.97, 2), "buy_hi": round(cp * 0.99, 2),
                    "sell_lo": round(cp * 1.04, 2), "sell_hi": round(cp * 1.06, 2), "hard_res": None, "res_is_hard": False,
                    "hard_dist_pct": 99.0, "zone_squeezed": False, "buy_timing": "K线不足60日，暂以基础区间参考", "sell_timing": "破下方参考线严格止损",
                },
                "why_pick": "基础行情快照（K线不足60日或非主板）", "core_risk": "历史数据不足，不参与四核模型评估",
                "price_xi": round(cp * 0.98, 2), "price_bo": round(cp * 1.04, 2), "price_sell": round(cp * 1.04, 2), "price_stop": round(cp * 0.95, 2),
                "today_res": round(cp * 1.04, 2), "tom_def": round(cp * 0.95, 2), "def_label": "参考止损", "tom_res": round(cp * 1.04, 2), "tom_res_name": "压",
                "c1_cmd": "K线不足60日或非主板", "c2_top": "-", "c2_bot": "-", "c3_top": "-", "c3_bot": "-", "c4_top": "今天不买｜数据不足", "c4_bot": "-",
                "has_fatal_risk": False, "blocked_reason": "K线不足60日或非主板",
                "lw_mingpan": lw_mp, "lw_anpan": lw_ap, "lw_ts": lw_ts, "signal": fb_sig, "signal_tip": fb_tip, "lw_keep": is_manual,
            })

    # V11.4 零噪音：云端若已有老王数据且判定踢出，直接静默清理自动选股
    kept_rows = []
    pruned_codes = set()
    for r in rows:
        if r.get("source") != "manual" and not r.get("hold_cost") and ("❌" in str(r.get("signal") or "")):
            pruned_codes.add(r["code"])
            continue
        kept_rows.append(r)
    if pruned_codes:
        pool = [x for x in pool if str(x.get("code", "")).strip() not in pruned_codes]
        pool_dirty = True
    rows = kept_rows

    if pool_dirty:
        save_pool(pool)

    rows.sort(
        key=lambda r: (
            tier_group_py(r),
            (r.get("rank_score") or 0) + (5 if r.get("pool_type") == "DRAGON" else (3 if r.get("pool_type") == "KW_RES" else 0)),
            int(r.get("focus_score") or 0),
        ),
        reverse=True,
    )

    is_diverge_py = bool(isinstance(market_breadth, dict) and market_breadth.get("is_diverge"))
    b_rank, d_rank, t_rank = 1, 1, 1
    for r in rows:
        lw_ts_r = str(r.get("lw_ts") or "").strip()
        if is_live_intraday:
            lw_age = v98.calc_trading_minutes_between(lw_ts_r, now_bj=now_bj) if lw_ts_r else None
            lw_exp = bool(lw_age is not None and (lw_age >= 9999 or lw_age >= v98.LW_EXPIRE_TRADE_MINS))
        else:
            lw_exp = bool(lw_ts_r and lw_ts_r[:10] < trade_date)

        pt = r.get("pool_type")
        hsl_v = v98.to_float(r.get("hsl"), 0.0)
        rr_v = v98.to_float(r.get("rr"), 0.0)
        is_slow_t1 = (pt not in ("DRAGON", "SLOW_BULL", "KW_SEED")) and (0 < hsl_v < 1.2)
        is_weak_mom = (pt not in ("DRAGON", "SLOW_BULL", "KW_SEED")) and (rr_v >= 1.20)
        feat_ok = (
            is_buyable_action(r)
            and (not is_diverge_py)
            and (int(r.get("focus_score") or 0) >= 54)
            and (not is_weak_mom)
            and (not is_slow_t1)
            and (int(r.get("rank_score") or 0) >= v98.FEATURED_MIN_SCORE)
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
        elif pt == "T_SWING":
            if t_rank <= 2:
                r["tswing_rank"] = t_rank
                t_rank += 1
        elif b_rank <= 3:
            r["buy_rank"] = b_rank
            b_rank += 1

    state_obj = {
        "update_time": now_str,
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

# === V11.6 第三段（watch_dashboard.py 全文件结束） ===