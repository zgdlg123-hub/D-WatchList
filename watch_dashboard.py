import datetime
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests

import core_v98 as v98

POOL_FILE = "stock_pool.json"
OCR_RESULT_FILE = "ocr_last_result.json"
HTML_OUT = "docs/index.html"
DATA_OUT = "docs/data.json"
CHARTS_OUT = "docs/charts.json"

DING_WEBHOOK = (os.environ.get("DING_WEBHOOK") or os.environ.get("DINGTALK_WEBHOOK") or "").strip()
PUSHPLUS_TOKEN = os.environ.get("PUSHPLUS_TOKEN", "").strip()
GITHUB_REPO = os.environ.get("GITHUB_REPOSITORY", "").strip()
EVENT_NAME = os.environ.get("GITHUB_EVENT_NAME", "manual").strip()
RUN_MODE = os.environ.get("RUN_MODE", "watch_only").strip()
CLEAR_OLD_AUTO = v98.env_flag("CLEAR_OLD_AUTO", False)

HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
  <title>V9.8 三赛道严选 + 老王暗盘 实操终端</title>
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
    .wrap { max-width: 1560px; margin: 0 auto; background: #fff; border-radius: 14px; padding: 14px; box-shadow: 0 2px 12px rgba(0,0,0,0.06); }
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
    .btn-chart { background: #1e293b; color: #ffd60a; }
    .btn-del { background: #fee2e2; color: #b91c1c; }
    .btn:disabled { opacity: 0.55; cursor: not-allowed; }
    .status-bar { display: none; background: #eff6ff; border: 1px solid #bfdbfe; color: #1d4ed8; padding: 8px 12px; border-radius: 8px; font-size: 13px; margin-bottom: 10px; line-height: 1.5; }
    .status-bar.show { display: block; }
    .status-bar.err { background: #fef2f2; border-color: #fecaca; color: #b91c1c; }
    .cards { display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; margin-bottom: 10px; }
    .card { background: #f8fafc; border-radius: 10px; padding: 8px 6px; text-align: center; border: 1px solid #e2e8f0; }
    .card .num { font-size: 18px; font-weight: 700; margin-top: 2px; }
    .card .lbl { font-size: 11px; color: #64748b; }
    .c-green { color: #15803d; } .c-amber { color: #b45309; } .c-red { color: #b91c1c; }
    .view-tabs { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 10px; }
    .vtab { border: 1px solid #cbd5e1; background: #f8fafc; color: #475569; border-radius: 999px; padding: 6px 12px; font-size: 12.5px; font-weight: 600; cursor: pointer; }
    .vtab.active { background: #0f172a; color: #ffd60a; border-color: #0f172a; }
    .table-box { overflow-x: auto; -webkit-overflow-scrolling: touch; border: 1px solid #e2e8f0; border-radius: 10px; }
    table { width: 100%; border-collapse: collapse; min-width: 1180px; font-size: 12.5px; }
    th, td { padding: 8px 7px; text-align: center; border-bottom: 1px solid #eef0f3; white-space: nowrap; }
    th { background: #f1f5f9; font-weight: 600; color: #334155; position: sticky; top: 0; }
    th.col-lw { background: #eef2ff; color: #3730a3; }
    th.col-v98 { background: #fdf4ff; color: #7e22ce; }
    td:first-child, th:first-child { position: sticky; left: 0; z-index: 1; text-align: left; padding-left: 10px; }
    th:first-child { background: #f1f5f9; z-index: 2; }
    .stk-cell { display: flex; align-items: center; gap: 7px; }
    .stk-chk { width: 16px; height: 16px; margin: 0; accent-color: #dc2626; cursor: pointer; flex-shrink: 0; }
    .stk-link { cursor: pointer; }
    tr.row-green td { background: #e8f8ec; }
    tr.row-yellow td { background: #fef9db; }
    tr.row-red td { background: #fdeaea; }
    tr.row-normal td { background: #ffffff; }
    .name { font-weight: 700; color: #0f172a; }
    .code { font-size: 11px; color: #64748b; display: block; }
    .tag { font-size: 11px; color: #7e22ce; font-weight: 700; display: block; }
    .sub { font-size: 11px; color: #64748b; display: block; max-width: 220px; overflow: hidden; text-overflow: ellipsis; }
    .up { color: #dc2626; font-weight: 600; }
    .down { color: #16a34a; font-weight: 600; }
    .badge { display: inline-block; padding: 3px 8px; border-radius: 999px; font-size: 12px; font-weight: 700; background: rgba(255,255,255,0.92); }
    .empty-td { padding: 28px 16px; color: #475569; font-size: 13.5px; line-height: 1.7; text-align: center; }
    .foot { margin-top: 10px; font-size: 11px; color: #94a3b8; text-align: right; line-height: 1.6; }
    .modal-bg { display: none; position: fixed; inset: 0; background: rgba(15,23,42,0.58); z-index: 99; align-items: center; justify-content: center; padding: 12px; }
    .modal-bg.show { display: flex; }
    .modal { background: #fff; border-radius: 14px; padding: 16px; width: 100%; max-width: 440px; box-shadow: 0 10px 30px rgba(0,0,0,0.22); max-height: 92vh; overflow-y: auto; }
    .modal h3 { margin: 0 0 8px 0; font-size: 16px; }
    .modal p { margin: 0 0 10px 0; font-size: 12px; color: #64748b; line-height: 1.5; }
    .modal textarea, .modal input[type="text"], .modal input[type="password"] { width: 100%; padding: 9px 10px; border: 1px solid #cbd5e1; border-radius: 8px; font-size: 14px; margin-bottom: 10px; }
    .chk-row { display: flex; align-items: center; gap: 8px; padding: 7px 4px; font-size: 13px; border-bottom: 1px solid #f1f5f9; }
    .chk-row input { width: 18px; height: 18px; }
    .modal-actions { display: flex; justify-content: flex-end; gap: 8px; margin-top: 12px; flex-wrap: wrap; }
    .test-box { font-size: 12px; padding: 8px 10px; border-radius: 8px; background: #f8fafc; border: 1px solid #e2e8f0; margin-bottom: 8px; display: none; line-height: 1.5; }

    /* 四联图暗黑专业看盘弹窗 */
    .chart-modal-bg { display: none; position: fixed; inset: 0; background: rgba(5,8,15,0.88); z-index: 120; overflow-y: auto; padding: 8px; }
    .chart-modal-bg.show { display: block; }
    .chart-sheet { max-width: 980px; margin: 0 auto; background: #0b0e14; color: #e6edf3; border: 1px solid #263147; border-radius: 14px; padding: 12px; }
    .cs-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; border-bottom: 1px solid #1f2937; padding-bottom: 8px; margin-bottom: 8px; }
    .cs-title { font-size: 16px; font-weight: 700; color: #fff; }
    .cs-sub { font-size: 11px; color: #8b949e; margin-top: 2px; }
    .cs-close { background: #334155; color: #fff; border: none; border-radius: 8px; padding: 6px 12px; font-size: 13px; font-weight: 700; cursor: pointer; }
    .verdict-banner { background: #161f30; border-left: 4px solid #ffd60a; border-radius: 8px; padding: 8px 10px; margin-bottom: 8px; font-size: 12.5px; line-height: 1.5; }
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
    .c-rad { height: 145px; width: 100%; }
  </style>
</head>
<body>
  <div class="wrap">
    <div class="top">
      <div>
        <h1>🎯 V9.8 三赛道严选 + 老王终审终端</h1>
        <div class="meta" id="metaLine">更新：-- ｜ 现价刷新：--</div>
      </div>
      <div class="meta" id="livePill" style="cursor:pointer;padding:4px 9px;background:#ecfdf5;color:#059669;border-radius:999px;font-weight:600;" onclick="toggleAutoLive()">🟢 现价15秒自动刷新</div>
    </div>

    <div class="toolbar">
      <button class="btn btn-purple" id="btnScreen" onclick="openScreenModal()">🎯 跑V9.8严选</button>
      <button class="btn btn-teal" onclick="goFetchLaowang()">⚡ 一键去老王终审</button>
      <button class="btn btn-green" id="btnLocalRefresh" onclick="refreshLocalFourCharts()">🔄 刷新四图(免遥控)</button>
      <button class="btn btn-primary" onclick="openAddModal()">➕ 批量加股</button>
      <button class="btn btn-gray" onclick="selectRejectedStocks()">🧹 勾选已淘汰</button>
      <button class="btn btn-red" id="btnBatchDel" onclick="openBatchDeleteModal()">🗑️ 批量删除</button>
      <button class="btn btn-amber" onclick="triggerFilePick()">📷 截图识股</button>
      <button class="btn btn-gray" id="btnRefreshFund" onclick="triggerCloudWatch('watch_only', '正在用云端 core_v98 重算280天全量四图...')">☁️ 云端重算</button>
      <button class="btn btn-gray" onclick="openImportModal()">📋 手动粘贴</button>
      <button class="btn btn-gray" id="btnBind" onclick="openPatModal()">⚙️ 绑定遥控器</button>
      <input type="file" id="ocrFileInput" accept="image/*" style="display:none" onchange="handleOcrFile(event)">
    </div>

    <div id="statusBar" class="status-bar"></div>

    <div class="cards">
      <div class="card"><div class="lbl">✅ 已过终审可买</div><div class="num c-green" id="cntPass">0</div></div>
      <div class="card"><div class="lbl">⏳ 待老王暗盘终审</div><div class="num c-amber" id="cntPending">0</div></div>
      <div class="card"><div class="lbl">⛔ 已淘汰/排雷</div><div class="num c-red" id="cntReject">0</div></div>
      <div class="card"><div class="lbl">监控池总数</div><div class="num" id="cntTotal">0</div></div>
    </div>

    <div class="view-tabs" id="viewTabs"></div>

    <div class="table-box">
      <table>
        <thead>
          <tr>
            <th>
              <div class="stk-cell">
                <input type="checkbox" class="stk-chk" id="chkAll" onchange="toggleSelectAll(this.checked)">
                <span>股票（点名称看四图）</span>
              </div>
            </th>
            <th class="col-v98">所属赛道 / 共振</th>
            <th>现价 / 涨幅</th>
            <th>换手 / 获利%</th>
            <th class="col-lw">老王明盘</th>
            <th class="col-lw">老王暗盘</th>
            <th>终审裁决（严格可买）</th>
            <th class="col-v98">图4指令 &amp; 仓位</th>
            <th>低吸 / 突破</th>
            <th>高抛 / 止损</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody id="tbody"></tbody>
      </table>
    </div>
    <div class="foot">
      严格实操原则：默认视图只显示【已过V9.8全检+老王终审可买】及【待去老王验真】的标的；未通过任何一道条件验证的票自动隐藏进「已淘汰」，宁缺毋滥。
    </div>
  </div>

  <!-- 交互式一主三副四联图弹窗 -->
  <div class="chart-modal-bg" id="chartModal" onclick="if(event.target===this) closeChartModal()">
    <div class="chart-sheet" id="chartSheet"></div>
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
        <button class="btn btn-teal" onclick="applyBatchImport()">一键填入并终审</button>
      </div>
    </div>
  </div>

  <!-- 跑 V9.8 全真选股弹窗 -->
  <div class="modal-bg" id="screenModal">
    <div class="modal">
      <h3>🎯 运行 V9.8 三赛道保守严选</h3>
      <p>只放行 0 红线且 100% 通过第一道技术全检的沪深主板票（三赛道分灯豁免 + 3日阶梯共振），未过关的直接淘汰不入池：</p>
      <label class="chk-row"><input type="checkbox" id="chk3Act" checked> 条件一：3图共振进攻（右侧/回踩/首启）</label>
      <label class="chk-row"><input type="checkbox" id="chk2Act" checked> 条件二：2图共振进攻（右侧/回踩/首启）</label>
      <label class="chk-row"><input type="checkbox" id="chk3Di" checked> 条件三：3图同底反转（豁免1/3灯·严卡低位）</label>
      <label class="chk-row"><input type="checkbox" id="chk2Di" checked> 条件四：2图同底反转（豁免1/3灯·严卡低位）</label>
      <label class="chk-row" style="border-bottom:none;color:#b45309;font-weight:600;">
        <input type="checkbox" id="chkClearOldAuto" checked> 选股前清空旧自动选股（只保留手动自选）
      </label>
      <div class="modal-actions">
        <button class="btn btn-gray" onclick="closeModal('screenModal')">取消</button>
        <button class="btn btn-purple" onclick="submitRunScreener()">立即严选</button>
      </div>
    </div>
  </div>

  <!-- 批量加股弹窗 -->
  <div class="modal-bg" id="addModal">
    <div class="modal">
      <h3>➕ 批量新增股票（支持中文名或代码）</h3>
      <p>可一次输入多只，用空格、逗号或换行隔开。例如：<br><b>贵州茅台 平安银行 000001</b></p>
      <textarea id="addInput" rows="4" placeholder="输入股票名称或6位代码..."></textarea>
      <input id="addGroup" type="text" value="手动自选" placeholder="分组名称（默认：手动自选）">
      <label class="chk-row" style="border-bottom:none;">
        <input type="checkbox" id="chkAutoLwAfterAdd" checked>
        入池并算完四图后，自动跳去老王补抓新股暗盘终审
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
      <h3>⚙️ 绑定 GitHub 遥控钥匙（建议选永不过期）</h3>
      <p>粘贴 <code>ghp_</code> 开头的经典钥匙（勾选 <b>repo</b> 与 <b>workflow</b>）。看四图、刷现价和抓老王暗盘无需钥匙。</p>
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
const V98_RISK_SET = new Set([1, 2, 3, 4, 5, 6, 7, 8, 13, 14, 26]);

let STATE = __INITIAL_DATA_JSON__;
let CHARTS_MAP = __INITIAL_CHARTS_JSON__;
let AUTO_LIVE = true;
let LIVE_TIMER = null;
let LAST_LIVE_TIME = "等待刷新";
let CUR_VIEW = "ACTIONABLE"; // 默认只看可买 + 待老王终审（彻底隐藏未过关）
let SELECTED_CODES = new Set();
let PENDING_DEL_CODES = [];
let ACTIVE_CHARTS = [];
let OPEN_CHART_CODE = null;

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
  if (st === 401 || /Bad credentials/i.test(msg)) return "钥匙已过期或无效，请在 GitHub 新建一把 No expiration(永不过期) 的 classic 钥匙并重绑";
  if (st === 403 || /Resource not accessible/i.test(msg)) return "钥匙权限不足（需同时勾选 repo 和 workflow）";
  if (st === 404 || /Not Found/i.test(msg)) return `未找到目标资源（仓库：${REPO || "未识别"}），请检查工作流或钥匙权限`;
  if (st === 422) return "工作流输入参数不匹配，请确认 .github/workflows/system.yml 已是最新版";
  if (/Failed to fetch|NetworkError|Load failed/i.test(msg)) return "手机当前网络连不上 api.github.com，请检查网络后重试";
  return msg;
}

function showStatus(msg, isErr) {
  const el = document.getElementById("statusBar");
  el.innerHTML = msg;
  el.className = "status-bar show" + (isErr ? " err" : "");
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
    showStatus("⚠️ 该操作需写入 GitHub 仓库，请先点「⚙️ 绑定遥控器」填入永不过期钥匙。", true);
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
    box.innerHTML = `✅ 连接成功！<br>仓库：<b>${esc(repoInfo.full_name || REPO)}</b>（写入权：${canPush ? "正常" : "未知"}）<br>工作流：<b>${esc(wf.name)}</b>（${esc(wf.path)}）`;
  } catch (e) {
    box.style.color = "#b91c1c";
    box.innerHTML = `❌ 检测失败：${esc(explainGhError(e))}`;
  }
}

function getLwCache() {
  try { return JSON.parse(localStorage.getItem(LW_CACHE_KEY) || "{}") || {}; } catch (_) { return {}; }
}
function saveLwCache(obj) {
  try { localStorage.setItem(LW_CACHE_KEY, JSON.stringify(obj)); } catch (_) {}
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
    return `<span class="sub">-</span>`;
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

// 与 core_v98.py 1:1 完全一致的第二道闸严格终审引擎
function combineV98AndLaowang(r) {
  const strictTechPass = Boolean(r.strict_tech_pass);
  const track = String(r.track || "");
  const sc = Number(r.status_code || 0);
  const basePos = Number(r.base_pos_pct != null ? r.base_pos_pct : (r.pos_pct || 0));
  const amtBase = Math.max(Number(r.amt_wan || 10000), 1000);
  const mpW = parseToWan(r.lw_mingpan);
  const apW = parseToWan(r.lw_anpan);
  const hasLw = !isNaN(mpW) || !isNaN(apW);
  const mp = isNaN(mpW) ? 0 : mpW;
  const ap = isNaN(apW) ? 0 : apW;
  const tot = mp + ap;
  const totRatio = tot / amtBase * 100.0;
  const apRatio = ap / amtBase * 100.0;
  const rej = r.reject_reason || "";

  if (!strictTechPass) {
    if (V98_RISK_SET.has(sc)) return ["❌ 风控破位·严禁买", rej || "四图触发风控排雷", false, false, 0];
    if (hasLw && mp > 0 && ap < 0 && (Math.abs(ap) >= 150 || Math.abs(apRatio) >= 1.2)) {
      return ["⚠️ 诱多排雷·禁追", "技术未过关且老王明拉暗砸", false, false, 0];
    }
    return ["⛔ 未过严选·已滤除", rej || "未通过V9.8三赛道全检", false, false, 0];
  }

  if (!hasLw) {
    return ["⏳ 待老王暗盘终审", `${track}技术全过·点「去老王」验真金`, false, true, 0];
  }

  if (mp > 0 && ap < 0 && (Math.abs(ap) >= 150 || Math.abs(apRatio) >= 1.2)) {
    return ["⚠️ 终审否决·明拉暗砸", `暗盘出${ap.toFixed(0)}万(${apRatio.toFixed(1)}%)·防诱多`, false, false, 0];
  }
  if (ap <= -200 && Math.abs(apRatio) >= 1.5) {
    return ["⚠️ 终审否决·暗盘出货", `暗盘净出${ap.toFixed(0)}万(${apRatio.toFixed(1)}%)`, false, false, 0];
  }

  if (track === "右侧进攻") {
    if (mp > 0 && ap > 0 && tot >= 300 && totRatio >= 2.0) {
      const fp = Math.min(Math.max(Math.round(basePos || 20), 15), 25);
      return [`🏆 S级·共振可买(${fp}%)`, `明暗双入+${tot.toFixed(0)}万(占额${totRatio.toFixed(1)}%)`, true, false, fp];
    }
    if (ap >= 250 && apRatio >= 2.0 && (mp >= 0 || ap >= Math.abs(mp) * 0.55)) {
      const fp = Math.min(Math.max(Math.floor(((basePos || 20) * 0.75) / 5) * 5, 10), 15);
      return [`✅ A级·暗吸可买(${fp}%)`, `强暗吸+${ap.toFixed(0)}万(占额${apRatio.toFixed(1)}%)`, true, false, fp];
    }
    return ["⛔ 终审淘汰·老王力度不足", `右侧需双入>=300万或强暗吸>=2%(现${totRatio >= 0 ? "+" : ""}${totRatio.toFixed(1)}%)`, false, false, 0];
  }

  if (track === "趋势回踩") {
    if (ap >= 120 && apRatio >= 1.2 && (mp >= 0 || ap >= Math.abs(mp) * 0.5)) {
      const fp = Math.min(Math.max(Math.round(basePos || 15), 10), 20);
      return [`✅ 缩量低吸买(${fp}%)`, `暗盘承接+${ap.toFixed(0)}万(占额${apRatio.toFixed(1)}%)·挂低吸`, true, false, fp];
    }
    return ["⛔ 终审淘汰·回踩缺暗盘承接", `暗盘仅${ap >= 0 ? "+" : ""}${ap.toFixed(0)}万(${apRatio >= 0 ? "+" : ""}${apRatio.toFixed(1)}%)未达1.2%`, false, false, 0];
  }

  if (track === "底部首启") {
    if (ap >= 150 && apRatio >= 1.5 && (tot >= 200 || (mp < 0 && ap >= Math.abs(mp) * 0.6))) {
      const fp = Math.min(Math.max(Math.round(basePos || 15), 10), 15);
      return [`✅ 底部首启买(${fp}%)`, `暗盘点火+${ap.toFixed(0)}万(占额${apRatio.toFixed(1)}%)·破今低撤`, true, false, fp];
    }
    return ["⛔ 终审淘汰·首启缺暗盘点火", `暗盘${ap >= 0 ? "+" : ""}${ap.toFixed(0)}万(${apRatio >= 0 ? "+" : ""}${apRatio.toFixed(1)}%)未达1.5%`, false, false, 0];
  }

  if (track === "底部反转") {
    if (ap >= 150 && apRatio >= 1.5 && (mp >= 0 || ap >= Math.abs(mp) * 0.6)) {
      return ["✅ 底部暗吸轻试(10%)", `强暗吸+${ap.toFixed(0)}万(占额${apRatio.toFixed(1)}%)·破今低止损`, true, false, 10];
    }
    return ["⛔ 终审淘汰·底部无真暗吸", `暗盘${ap >= 0 ? "+" : ""}${ap.toFixed(0)}万(${apRatio >= 0 ? "+" : ""}${apRatio.toFixed(1)}%)未达1.5%`, false, false, 0];
  }

  return ["⛔ 未过终审·已滤除", "不符合实操买入条件", false, false, 0];
}

function signalRankJs(r) {
  const sig = r.signal || "";
  if (sig.includes("S级")) return 10;
  if (sig.includes("A级")) return 9;
  if (sig.includes("缩量低吸")) return 8;
  if (sig.includes("底部首启")) return 7;
  if (sig.includes("底部暗吸")) return 6;
  if (r.pending_lw) return 5;
  if (sig.includes("终审淘汰")) return 3;
  if (sig.includes("终审否决") || sig.includes("诱多")) return 2;
  return 1;
}

function applyCombinedVerdict(r) {
  if (r.base_pos_pct == null) r.base_pos_pct = Number(r.pos_pct || 0);
  const [sig, tip, finalPass, pendingLw, finalPos] = combineV98AndLaowang(r);
  r.signal = sig;
  r.signal_tip = tip;
  r.final_pass = finalPass;
  r.pending_lw = pendingLw;
  r.final_pos = finalPos;
}

function sortRows() {
  if (!Array.isArray(STATE.rows)) return;
  STATE.rows.sort((a, b) => {
    const diff = signalRankJs(b) - signalRankJs(a);
    if (diff !== 0) return diff;
    const ld = (b.lights || 0) - (a.lights || 0);
    if (ld !== 0) return ld;
    return (b.final_pos || 0) - (a.final_pos || 0);
  });
}

function mergeCachedLaowangIntoState() {
  const cache = getLwCache();
  const rows = STATE.rows || [];
  let hasLwCnt = 0;
  let cacheChanged = false;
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
    applyCombinedVerdict(r);
  });
  sortRows();
  if (cacheChanged) saveLwCache(cache);
  if (hasLwCnt > 0) STATE.lw_status = `老王 ${hasLwCnt}/${rows.length}`;
}

async function refreshLocalFourCharts() {
  const btn = document.getElementById("btnLocalRefresh");
  if (btn) { btn.disabled = true; btn.textContent = "⏳ 刷新中..."; }
  try {
    try {
      const [r1, r2] = await Promise.all([
        fetch("./data.json?_=" + Date.now(), { cache: "no-store" }),
        fetch("./charts.json?_=" + Date.now(), { cache: "no-store" }),
      ]);
      if (r1.ok) {
        const d = await r1.json();
        if (d && Array.isArray(d.rows)) STATE = d;
      }
      if (r2.ok) {
        const c = await r2.json();
        if (c && typeof c === "object") CHARTS_MAP = c;
      }
    } catch (_) {}

    mergeCachedLaowangIntoState();
    refreshLiveQuotes(true);
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = "🔄 刷新四图(免遥控)"; }
  }
}

function goFetchLaowang(customCodes) {
  const rows = STATE.rows || [];
  let codes = [];
  if (Array.isArray(customCodes) && customCodes.length) {
    codes = customCodes.map(c => String(c).trim()).filter(Boolean);
  } else {
    // 优先只抓通过第一道技术全检的票 + 手动自选票，极速完成终审
    const targetRows = rows.filter(r => r.strict_tech_pass || r.source === "manual");
    codes = (targetRows.length ? targetRows : rows).map(r => String(r.code).trim()).filter(Boolean);
  }
  if (!codes.length) return alert("当前没有需要抓老王终审的股票");
  const backUrl = location.origin + location.pathname;
  const target = `https://stock.ossec.cn/tools#dwl_codes=${encodeURIComponent(codes.join(","))}&dwl_back=${encodeURIComponent(backUrl)}`;
  showStatus(`🚀 正在携带 ${codes.length} 只待终审股票前往老王极速验证暗盘...`, false);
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
  const byName = wfs.find(w => /V9\.8|选股|盯盘/i.test(w.name || ""));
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
    await ghUpdateJsonWithRetry("docs/data.json", () => STATE, "同步严选终审状态", {});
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
    applyCombinedVerdict(r);
    matched++;
  });

  if (matched > 0) {
    saveLwCache(cache);
    sortRows();
    const passCnt = rows.filter(r => r.final_pass).length;
    const totalLw = rows.filter(r => r.lw_mingpan != null || r.lw_anpan != null).length;
    STATE.lw_status = `老王 ${totalLw}/${rows.length}`;
    STATE.update_time = new Date().toTimeString().slice(0, 5);
    CUR_VIEW = "ACTIONABLE";
    renderTable();
    const cloudSaved = await persistStateToGitHub();
    const tip = cloudSaved ? "已同步永久保存" : "已保存在本机";
    showStatus(`✅ ${isAuto ? "老王终审完成！" : "导入终审完成！"}核验 ${matched} 只，最终【过关可买 ${passCnt} 只】（其余不达标已自动隐藏），${tip}。`, false);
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

function getVisibleRows() {
  const rows = STATE.rows || [];
  if (CUR_VIEW === "ACTIONABLE") return rows.filter(r => r.final_pass || r.pending_lw);
  if (CUR_VIEW === "PASS_ONLY") return rows.filter(r => r.final_pass);
  if (CUR_VIEW === "REJECTED") return rows.filter(r => !r.final_pass && !r.pending_lw);
  return rows;
}

function setView(v) {
  CUR_VIEW = v;
  renderTable();
}

function renderViewTabs() {
  const rows = STATE.rows || [];
  const passCnt = rows.filter(r => r.final_pass).length;
  const pendCnt = rows.filter(r => r.pending_lw).length;
  const rejCnt = rows.filter(r => !r.final_pass && !r.pending_lw).length;
  const tabs = [
    { key: "ACTIONABLE", label: `🎯 实操终审池 (${passCnt + pendCnt})` },
    { key: "PASS_ONLY", label: `✅ 仅看已过终审 (${passCnt})` },
    { key: "REJECTED", label: `⛔ 已淘汰 (${rejCnt})` },
    { key: "ALL", label: `📋 全部池子 (${rows.length})` },
  ];
  document.getElementById("viewTabs").innerHTML = tabs.map(t =>
    `<button class="vtab ${CUR_VIEW === t.key ? "active" : ""}" onclick="setView('${t.key}')">${t.label}</button>`
  ).join("");
}

function updateSelectUI() {
  const rows = STATE.rows || [];
  const validSet = new Set(rows.map(r => String(r.code).trim()));
  for (const c of Array.from(SELECTED_CODES)) if (!validSet.has(c)) SELECTED_CODES.delete(c);
  const cnt = SELECTED_CODES.size;
  const btn = document.getElementById("btnBatchDel");
  if (btn) btn.textContent = cnt > 0 ? `🗑️ 批量删除(${cnt})` : "🗑️ 批量删除";

  const vis = getVisibleRows();
  const visCheckedCnt = vis.filter(r => SELECTED_CODES.has(String(r.code).trim())).length;
  const chkAll = document.getElementById("chkAll");
  if (chkAll) chkAll.checked = vis.length > 0 && visCheckedCnt === vis.length;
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

function selectRejectedStocks() {
  SELECTED_CODES.clear();
  const rej = (STATE.rows || []).filter(r => !r.final_pass && !r.pending_lw);
  if (!rej.length) {
    showStatus("✅ 当前池子里没有已淘汰的股票，无需清理。", false);
    return;
  }
  rej.forEach(r => SELECTED_CODES.add(String(r.code).trim()));
  CUR_VIEW = "REJECTED";
  renderTable();
  showStatus(`🧹 已切换到「已淘汰」并勾选全部 ${rej.length} 只未过关标的，确认后点「🗑️ 批量删除」即可清空。`, false);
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
  if (!list.length) return showStatus("ℹ️ 请先勾选股票左侧方框（或点「🧹 勾选已淘汰」），再点批量删除。", false);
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
    delSet.forEach(c => { delete cache[c]; SELECTED_CODES.delete(c); });
    saveLwCache(cache);
    renderTable();
    closeModal("deleteModal");
    await persistStateToGitHub();
    showStatus(`✅ 已移出 ${delSet.size} 只股票并同步云端保存！`, false);
  } catch (e) {
    closeModal("deleteModal");
    showStatus(`❌ 删除失败：${esc(explainGhError(e))}`, true);
  } finally {
    btn.disabled = false; btn.textContent = "确认删除"; PENDING_DEL_CODES = [];
  }
}

// 交互式一主三副四联图弹窗
function disposeCharts() {
  ACTIVE_CHARTS.forEach(c => { try { c.dispose(); } catch (_) {} });
  ACTIVE_CHARTS = [];
}
function closeChartModal() {
  OPEN_CHART_CODE = null;
  disposeCharts();
  document.getElementById("chartModal").classList.remove("show");
}
function openFourCharts(code) {
  const cStr = String(code).trim();
  const s = (STATE.rows || []).find(x => String(x.code).trim() === cStr);
  if (!s) return;
  OPEN_CHART_CODE = cStr;
  const chartData = CHARTS_MAP[cStr];
  const pct = Number(s.change_pct || 0);
  const pctColor = pct >= 0 ? "#ff453a" : "#30d158";
  const lwLine = `老王明盘 ${fmtWanOrYi(s.lw_mingpan)} ｜ 暗盘 ${fmtWanOrYi(s.lw_anpan)}`;
  const showPos = s.final_pass ? (s.final_pos || 0) : 0;

  document.getElementById("chartSheet").innerHTML = `
    <div class="cs-head">
      <div>
        <div class="cs-title">${esc(s.code)} ${esc(s.name)} <span style="color:${pctColor};margin-left:6px;">${Number(s.price||0).toFixed(2)} (${pct>=0?'+':''}${pct.toFixed(2)}%)</span></div>
        <div class="cs-sub">${esc(s.hy_name || "主板")}｜${s.mv || "-"}亿｜${esc(s.v98_tag || "")}｜${esc(s.resonance_desc || "")}｜${esc(s.data_src || "")}</div>
      </div>
      <button class="cs-close" onclick="closeChartModal()">关闭 ✕</button>
    </div>
    <div class="verdict-banner">
      <div><b>终审裁决：${esc(s.signal)}</b>（${esc(s.signal_tip)}）</div>
      <div style="margin-top:3px;color:#cbd5e1;">${lwLine} ｜ 命中：${esc(s.hit_charts || "单票全检")} ｜ 成交额约 ${s.amt_yi ?? "-"}亿</div>
    </div>
    <div class="kv-grid">
      <div class="kv"><div class="k">终审建议仓位</div><div class="v" style="color:#ffd60a">${showPos}%</div></div>
      <div class="kv"><div class="k">低吸 / 突破</div><div class="v" style="color:#64d2ff">${s.price_xi || "-"} / ${s.price_bo || "-"}</div></div>
      <div class="kv"><div class="k">高抛 / 止损</div><div class="v" style="color:#ff8a80">${s.price_sell || "-"} / ${s.price_stop || "-"}</div></div>
      <div class="kv"><div class="k">超板 / 盈亏比</div><div class="v" style="color:#fff">${s.alpha_hy != null ? (s.alpha_hy >= 0 ? "+" : "") + s.alpha_hy + "%" : "-"} / ${s.rr || "-"}</div></div>
    </div>
    <div class="pane-box">
      <div class="pane-txt" style="color:#ffd60a"><b>图1·V9.8融通主图：</b>${esc(s.c1_cmd || "-")}｜获利${s.winner ?? "-"}%｜${esc(s.def_label || "明防")}${s.tom_def ?? "-"} / 明压${s.tom_res ?? "-"}</div>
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
      <div class="pane-txt" style="color:#ffd60a"><b>图4·RS风控雷达(今日)：</b>${esc(s.c4_top || "-")}</div>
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
    document.getElementById("ch1").innerHTML = '<div style="padding:30px;text-align:center;color:#f87171;">图表库仍在加载，请稍等 2 秒后关闭重开此图</div>';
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
    c4.setOption({
      backgroundColor: "#0b0e14", animation: false, grid, tooltip: { trigger: "axis" },
      xAxis: { type: "category", data: d.dates, axisLabel: { color: "#6e7681", fontSize: 10 } },
      yAxis: { min: -7, max: 7, splitLine: { lineStyle: { color: "#1b2230" } }, axisLabel: { show: false } },
      series: [
        { name: "积极信号", type: "bar", stack: "r", data: d.c4_pos, label: { show: true, position: "top", formatter: p => p.data.lbl || "", color: "#ffd60a", fontSize: 11, fontWeight: "bold" } },
        { name: "风控排雷", type: "bar", stack: "r", data: d.c4_neg, label: { show: true, position: "bottom", formatter: p => p.data.lbl || "", color: "#00d966", fontSize: 11, fontWeight: "bold" } },
        { name: "挤压蓄势", type: "scatter", symbolSize: 5, data: (d.squeeze || []).map((v, idx) => v ? [idx, 0] : null).filter(Boolean), itemStyle: { color: "#ffd60a" } }
      ]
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
  const passCnt = allRows.filter(r => r.final_pass).length;
  const pendCnt = allRows.filter(r => r.pending_lw).length;
  const rejCnt = allRows.filter(r => !r.final_pass && !r.pending_lw).length;

  renderViewTabs();
  const visRows = getVisibleRows();

  const htmlList = visRows.map(r => {
    const codeStr = String(r.code).trim();
    const sig = r.signal || "⛔ 未过严选·已滤除";
    let rowCls = "row-normal";
    if (r.final_pass) rowCls = "row-green";
    else if (r.pending_lw) rowCls = "row-yellow";
    else rowCls = "row-red";

    const chg = Number(r.change_pct || 0);
    const chgCls = chg > 0 ? "up" : (chg < 0 ? "down" : "");
    let srcTag = r.source === "manual" ? "📌手动" : ("🤖" + String(r.added_date || "").slice(5));
    if (Number(r.hit_times || 1) >= 2) srcTag += " 🔥" + r.hit_times + "选";

    const trackSub = r.resonance_desc ? `${r.hy_name || ""} · ${r.resonance_desc}` : `${r.hy_name || r.group || ""} · ${srcTag}`;
    const v98Cell = `<span class="tag">${esc(r.v98_tag || "-")}</span><span class="sub">${esc(trackSub)}</span>`;
    const priceCell = `<b>${Number(r.price || 0).toFixed(2)}</b><span class="sub ${chgCls}">${chg >= 0 ? "+" : ""}${chg.toFixed(2)}%</span>`;
    const turnCell = `${Number(r.hsl || 0).toFixed(1)}%<span class="sub">获利 ${r.winner != null ? r.winner + "%" : "-"}</span>`;
    const buyPair = (r.price_xi || r.price_bo) ? `吸 ${r.price_xi || "-"}<span class="sub">破 ${r.price_bo || "-"}</span>` : "-";
    const sellPair = (r.price_sell || r.price_stop) ? `抛 ${r.price_sell || "-"}<span class="sub">止 ${r.price_stop || "-"}</span>` : "-";
    const showPos = r.final_pass ? (r.final_pos || 0) : 0;
    const cmdCell = `<span style="font-weight:600;">${esc((r.c4_top || "-").slice(0, 18))}</span><span class="sub">终审仓${showPos}% · 盈亏比${r.rr ?? "-"}</span>`;
    const isChecked = SELECTED_CODES.has(codeStr) ? "checked" : "";

    return `<tr class="${rowCls}" data-code="${esc(codeStr)}">
      <td>
        <div class="stk-cell">
          <input type="checkbox" class="stk-chk row-chk" ${isChecked} onchange="toggleRowSelect('${esc(codeStr)}', this.checked)">
          <div class="stk-link" onclick="openFourCharts('${esc(codeStr)}')">
            <span class="name">${esc(r.name)}</span>
            <span class="code">${esc(codeStr)} · ${r.lights ?? "-"}灯</span>
          </div>
        </div>
      </td>
      <td>${v98Cell}</td>
      <td>${priceCell}</td>
      <td>${turnCell}</td>
      <td>${fmtWanOrYi(r.lw_mingpan)}</td>
      <td>${fmtWanOrYi(r.lw_anpan)}</td>
      <td><span class="badge">${esc(sig)}</span><span class="sub">${esc(r.signal_tip || "")}</span></td>
      <td style="text-align:left;">${cmdCell}</td>
      <td>${buyPair}</td>
      <td>${sellPair}</td>
      <td>
        <button class="btn-mini btn-chart" onclick="openFourCharts('${esc(codeStr)}')">📊四图</button>
        <button class="btn-mini btn-del" onclick="openSingleDeleteModal('${esc(codeStr)}','${esc(r.name)}')">删</button>
      </td>
    </tr>`;
  });

  if (htmlList.length) {
    document.getElementById("tbody").innerHTML = htmlList.join("");
  } else {
    let emptyMsg = "当前股票池为空，请点上方「🎯 跑V9.8严选」或「➕ 批量加股」。";
    if (allRows.length > 0 && (CUR_VIEW === "ACTIONABLE" || CUR_VIEW === "PASS_ONLY")) {
      emptyMsg = `<b>🛡️ 当前无同时通过【V9.8三赛道严选 + 老王暗盘终审】的实操买点</b><br>宁缺毋滥，空仓管住手！（已有 ${rejCnt} 只不达标标的自动隐藏，可点上方「⛔ 已淘汰」复盘原因或点「🧹 勾选已淘汰」一键清理）`;
    } else if (CUR_VIEW === "REJECTED") {
      emptyMsg = "✅ 当前没有已淘汰的股票。";
    }
    document.getElementById("tbody").innerHTML = `<tr><td colspan="11" class="empty-td">${emptyMsg}</td></tr>`;
  }

  document.getElementById("cntPass").textContent = passCnt;
  document.getElementById("cntPending").textContent = pendCnt;
  document.getElementById("cntReject").textContent = rejCnt;
  document.getElementById("cntTotal").textContent = allRows.length;
  document.getElementById("metaLine").textContent =
    `上证 ${STATE.sh_close || "--"} (${STATE.sh_pct || "--"}%·${STATE.env || "--"}) ｜ ${STATE.data_src || ""} ｜ ${STATE.lw_status || "待老王终审"} ｜ 现价：${LAST_LIVE_TIME}`;
  updateSelectUI();
}

function refreshLiveQuotes(manual) {
  const rows = STATE.rows || [];
  if (!rows.length) {
    if (manual) showStatus("ℹ️ 当前股票池为空。", false);
    return;
  }
  const syms = rows.map(r => getPrefix(r.code) + r.code);
  const old = document.getElementById("qqQuoteScript");
  if (old) old.remove();

  const sc = document.createElement("script");
  sc.id = "qqQuoteScript";
  sc.charset = "gbk";
  sc.src = "https://qt.gtimg.cn/q=" + syms.join(",") + "&_=" + Date.now();
  sc.onload = () => {
    let updated = 0;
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
      const highP = parseFloat(p[33]);
      const lowP = parseFloat(p[34]);
      const hsl = parseFloat(p[38]);
      const ts = String(p[30] || "");
      const mmdd = ts.length >= 8 ? (ts.slice(4, 6) + "-" + ts.slice(6, 8)) : "";
      if (price > 0) {
        r.price = price;
        if (prev > 0) r.change_pct = (price - prev) / prev * 100;
        if (!isNaN(hsl)) r.hsl = hsl;
        if (p[1]) r.name = p[1];
        const ch = CHARTS_MAP[codeStr];
        if (ch && Array.isArray(ch.dates) && Array.isArray(ch.ohlc) && ch.dates.length) {
          const lastIdx = ch.dates.length - 1;
          if (mmdd && ch.dates[lastIdx] === mmdd && openP > 0 && highP > 0 && lowP > 0) {
            ch.ohlc[lastIdx] = [openP, price, lowP, highP];
          }
        }
        applyCombinedVerdict(r);
        updated++;
      }
    });
    sortRows();
    LAST_LIVE_TIME = new Date().toTimeString().slice(0, 8);
    renderTable();
    if (OPEN_CHART_CODE) openFourCharts(OPEN_CHART_CODE);
    if (manual) showStatus(`✅ 免遥控刷新完成：已同步 ${updated} 只股票实时现价、当日 K 线与终审状态（${LAST_LIVE_TIME}）`, false);
  };
  sc.onerror = () => {
    if (manual) showStatus("⚠️ 实时行情拉取超时，请稍后再试。", true);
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
      mergeCachedLaowangIntoState();
      renderTable();
      refreshLiveQuotes(false);
    }
    try {
      const { data: chData } = await ghGetJsonFile("docs/charts.json");
      if (chData && typeof chData === "object") CHARTS_MAP = chData;
    } catch (_) {}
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
          await syncLatestDataFromGh();
          showStatus(`✅ 云端V9.8严选完成（耗时 ${sec} 秒）！请点「⚡ 一键去老王终审」完成最终核验。`, false);
          isSuccess = true;
        } else {
          showStatus(`⚠️ 云端任务失败（${run.conclusion}），请查看 GitHub Actions 报错日志。`, true);
        }
        break;
      } else {
        showStatus(`⏳ ${tipMsg}（已用 ${sec} 秒，状态：${run.status}）`, false);
      }
    }
    if (!done) showStatus("⏳ 云端仍在运行，稍后点「🔄 刷新四图(免遥控)」同步结果。", false);
    return isSuccess;
  } catch (e) {
    showStatus("❌ 遥控触发失败：" + esc(explainGhError(e)), true);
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
  await triggerCloudWatch("screen_and_watch", "正在用 core_v98 严选全主板（未过关直接淘汰，约 90 秒）...", inputs);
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
    showStatus(`正在加入 ${resolved.map(x => x.name + "(" + x.code + ")").join("、")}...`, false);
    const today = new Date(Date.now() + 8 * 3600000).toISOString().slice(0, 10);
    const addedCodes = [];

    await ghUpdateJsonWithRetry("stock_pool.json", pool => {
      const list = Array.isArray(pool) ? pool : [];
      const exist = new Set(list.map(x => String(x.code).trim()));
      for (const s of resolved) {
        if (!exist.has(s.code)) {
          list.unshift({ code: s.code, name: s.name, group, source: "manual", added_date: today });
          exist.add(s.code);
          addedCodes.push(s.code);
        }
      }
      return list;
    }, `网页批量新增股票 ${resolved.length} 只`, []);

    if (addedCodes.length > 0) {
      const failTip = failed.length ? `（未识别：${failed.join("、")}）` : "";
      const ok = await triggerCloudWatch("watch_only", `已加入 ${addedCodes.length} 只新股${failTip}，正在算四联图与严选体检...`);
      if (ok && autoLw) {
        showStatus(`✅ 四图体检完成！即将自动跳去老王，只补抓这 ${addedCodes.length} 只新股暗盘终审...`, false);
        setTimeout(() => goFetchLaowang(addedCodes), 800);
      }
    } else {
      showStatus("所选股票已在监控池中，无需重复添加。", false);
    }
  } catch (e) {
    showStatus("❌ 新增股票失败：" + esc(explainGhError(e)), true);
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
    await triggerCloudWatch("ocr_and_watch", "截图已上传，云端正在 OCR 识别股票并做严选体检（约 45 秒）...");
  } catch (e) {
    showStatus("❌ 截图上传失败：" + esc(explainGhError(e)), true);
  }
}

window.addEventListener("resize", () => ACTIVE_CHARTS.forEach(c => { try { c.resize(); } catch (_) {} }));

(async () => {
  updateBindBtn();
  mergeCachedLaowangIntoState();
  renderTable();
  refreshLiveQuotes(false);
  startLiveLoop();
  await syncLatestDataFromGh();
  await receiveLaowangFromHash();
})();
</script>
</body>
</html>
"""


def get_pages_url():
    if "/" not in GITHUB_REPO:
        return ""
    owner, repo = GITHUB_REPO.split("/", 1)
    return f"https://{owner.lower()}.github.io/{repo}/"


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
        if prev.get("trade_date") != trade_date:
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


def merge_screener_into_pool(pool, screen_items, trade_date, clear_old_auto=False):
    if clear_old_auto:
        pool = [x for x in pool if x.get("source") == "manual"]

    by_code = {str(x.get("code", "")).strip(): x for x in pool}
    new_add = []

    for s in screen_items:
        code = str(s["code"]).strip()
        grp = s.get("track") or ("V9.8进攻" if s["pool"] == "ACTIVE" else "V9.8筑底")
        if code in by_code:
            item = by_code[code]
            if item.get("added_date") != trade_date:
                item["hit_times"] = int(item.get("hit_times", 1)) + 1
                item["added_date"] = trade_date
            item["v98_tag"] = s["v98_tag"]
            item["def_price"] = s["tom_def"]
            item["res_price"] = s["tom_res"]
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
                "v98_tag": s["v98_tag"],
                "def_price": s["tom_def"],
                "res_price": s["tom_res"],
            }
            new_add.append(entry)
            by_code[code] = entry

    merged = new_add + pool
    save_pool(merged)
    return merged


def signal_rank(row: dict) -> int:
    sig = row.get("signal", "")
    if "S级" in sig:
        return 10
    if "A级" in sig:
        return 9
    if "缩量低吸" in sig:
        return 8
    if "底部首启" in sig:
        return 7
    if "底部暗吸" in sig:
        return 6
    if row.get("pending_lw"):
        return 5
    if "终审淘汰" in sig:
        return 3
    if "终审否决" in sig or "诱多" in sig:
        return 2
    return 1


def render_outputs(state_obj, charts_map):
    os.makedirs(os.path.dirname(HTML_OUT), exist_ok=True)
    with open(DATA_OUT, "w", encoding="utf-8") as f:
        json.dump(state_obj, f, ensure_ascii=False, indent=2)
    with open(CHARTS_OUT, "w", encoding="utf-8") as f:
        json.dump(charts_map, f, ensure_ascii=False)

    data_str = json.dumps(state_obj, ensure_ascii=False).replace("</", "<\\/")
    charts_str = json.dumps(charts_map, ensure_ascii=False).replace("</", "<\\/")
    page = (
        HTML_TEMPLATE
        .replace("__REPO_FULL_NAME__", GITHUB_REPO)
        .replace("__INITIAL_DATA_JSON__", data_str)
        .replace("__INITIAL_CHARTS_JSON__", charts_str)
    )
    with open(HTML_OUT, "w", encoding="utf-8") as f:
        f.write(page)
    print(f"✅ 已生成严选看板 {HTML_OUT}、数据 {DATA_OUT} 与四联图包 {CHARTS_OUT}", flush=True)


def push_notifications(title: str, md_text: str):
    if DING_WEBHOOK:
        try:
            body = md_text if "盯盘" in md_text else f"【盯盘提醒】\n\n{md_text}"
            resp = requests.post(
                DING_WEBHOOK,
                json={"msgtype": "markdown", "markdown": {"title": title, "text": body}},
                timeout=12,
            )
            print("钉钉推送返回：", resp.status_code, resp.text, flush=True)
        except Exception as e:
            print("钉钉推送失败：", e, flush=True)
    if PUSHPLUS_TOKEN:
        try:
            resp = requests.post(
                "https://www.pushplus.plus/send",
                json={"token": PUSHPLUS_TOKEN, "title": title, "content": md_text, "template": "markdown"},
                timeout=12,
            )
            print("PushPlus推送返回：", resp.status_code, resp.text, flush=True)
        except Exception as e:
            print("PushPlus推送失败：", e, flush=True)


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

    is_live_intraday = (trade_date == today_str) and (0 < from_open < 240)
    env_txt = "冰点" if idx_info["freeze"] else ("急跌" if idx_info["crash"] else ("分化" if idx_info["diverge"] else "正常"))
    stock_to_hy = v98.fetch_em_industry_maps()
    prev_lw = load_prev_lw(trade_date)

    pool = load_pool()
    precomputed = {}
    screen_summary = ""

    do_screen = (RUN_MODE == "screen_and_watch") or (EVENT_NAME == "schedule")
    if do_screen:
        active_list, di_list, stat = v98.run_full_screener(
            idx_map, stock_to_hy, is_live_intraday, from_open
        )
        picked = active_list[:15] + di_list[:10]
        for s in picked:
            precomputed[s["code"]] = s
        clear_flag = CLEAR_OLD_AUTO or (EVENT_NAME == "schedule")
        pool = merge_screener_into_pool(pool, picked, trade_date, clear_old_auto=clear_flag)
        screen_summary = f"三赛道严选过关：进攻/回踩/首启 {len(active_list)} 只 · 底部反转 {len(di_list)} 只"
        print(screen_summary, flush=True)

    if not pool:
        render_outputs({
            "update_time": now_str, "trade_date": trade_date,
            "sh_close": f"{idx_info['close']:.2f}", "sh_pct": f"{idx_info['pct']:+.2f}",
            "env": env_txt, "data_src": idx_info["src"], "lw_status": "空池", "rows": [],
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
        print(f"使用 core_v98 计算池内 {len(need_calc)} 只股票四联图与严选体检...", flush=True)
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
    data_src_label = idx_info["src"]

    for item in pool:
        code = str(item["code"]).strip()
        sym = v98.code_to_symbol(code)
        rt = qt_map.get(sym)
        res = precomputed.get(code)
        if not rt and not res:
            continue

        lw_mp, lw_ap = prev_lw.get(code, (None, None))
        if lw_mp is not None or lw_ap is not None:
            lw_kept += 1
        mp_w = parse_lw_to_wan(lw_mp)
        ap_w = parse_lw_to_wan(lw_ap)

        if res:
            data_src_label = res["data_src"]
            charts_map[code] = res["chart"]
            sig, sig_tip, final_pass, pending_lw, final_pos = v98.combine_v98_and_laowang(
                res["strict_tech_pass"],
                res["track"],
                res["status_code"],
                res["pos_pct"],
                res["amt_wan"],
                mp_w,
                ap_w,
                res["reject_reason"],
            )
            rows.append({
                "code": code,
                "name": res["name"],
                "group": item.get("group", "观察"),
                "source": item.get("source", "manual"),
                "added_date": item.get("added_date", trade_date),
                "hit_times": int(item.get("hit_times", 1)),
                "pool_type": res["pool"],
                "strict_tech_pass": res["strict_tech_pass"],
                "track": res["track"],
                "resonance_desc": res["resonance_desc"],
                "reject_reason": res["reject_reason"],
                "v98_tag": res["v98_tag"],
                "hit_charts": res["hit_charts"],
                "hy_name": res["hy_name"],
                "data_src": res["data_src"],
                "mv": res["mv"],
                "amt_wan": res["amt_wan"],
                "amt_yi": res["amt_yi"],
                "price": res["close"],
                "change_pct": res["pct"],
                "hsl": res["turn"],
                "winner": res["winner"],
                "scr": res["scr"],
                "lights": res["lights"],
                "rr": res["rr"],
                "alpha_hy": res["alpha_hy"],
                "status_code": res["status_code"],
                "base_pos_pct": res["pos_pct"],
                "pos_pct": res["pos_pct"],
                "final_pos": final_pos,
                "final_pass": final_pass,
                "pending_lw": pending_lw,
                "price_xi": res["price_xi"],
                "price_bo": res["price_bo"],
                "price_sell": res["price_sell"],
                "price_stop": res["price_stop"],
                "tom_def": res["tom_def"],
                "def_label": res["def_label"],
                "tom_res": res["tom_res"],
                "c1_cmd": res["c1_cmd"],
                "c2_top": res["c2_top"],
                "c2_bot": res["c2_bot"],
                "c3_top": res["c3_top"],
                "c3_bot": res["c3_bot"],
                "c4_top": res["c4_top"],
                "c4_bot": res["c4_bot"],
                "lw_mingpan": lw_mp,
                "lw_anpan": lw_ap,
                "signal": sig,
                "signal_tip": sig_tip,
            })
        else:
            chg = ((rt["close"] - rt["prev_close"]) / rt["prev_close"] * 100.0) if rt["prev_close"] > 0 else 0.0
            amt_w = round(rt["amount"] / 10000.0, 1)
            sig, sig_tip, final_pass, pending_lw, final_pos = v98.combine_v98_and_laowang(
                False, "", 0, 0, amt_w, mp_w, ap_w, "K线不足60日或非主板"
            )
            rows.append({
                "code": code,
                "name": rt["name"] or item.get("name", code),
                "group": item.get("group", "观察"),
                "source": item.get("source", "manual"),
                "added_date": item.get("added_date", trade_date),
                "hit_times": int(item.get("hit_times", 1)),
                "pool_type": "DIAG",
                "strict_tech_pass": False,
                "track": "",
                "resonance_desc": "",
                "reject_reason": "K线不足60日或非主板",
                "v98_tag": "未过严选｜次新/非主板",
                "hit_charts": "基础行情",
                "hy_name": "-",
                "data_src": "基础快照",
                "mv": round(rt["float_mv"], 0),
                "amt_wan": amt_w,
                "amt_yi": round(amt_w / 10000.0, 2),
                "price": round(rt["close"], 2),
                "change_pct": round(chg, 2),
                "hsl": round(rt["turnover"], 1),
                "winner": None, "scr": None, "lights": 0, "rr": None, "alpha_hy": None,
                "status_code": 0, "base_pos_pct": 0, "pos_pct": 0, "final_pos": 0,
                "final_pass": False, "pending_lw": False,
                "price_xi": 0, "price_bo": 0, "price_sell": 0, "price_stop": 0,
                "tom_def": None, "def_label": "明防", "tom_res": None,
                "c1_cmd": "K线不足60日或非主板", "c2_top": "-", "c2_bot": "-",
                "c3_top": "-", "c3_bot": "-", "c4_top": "今天不买｜数据不足", "c4_bot": "-",
                "lw_mingpan": lw_mp, "lw_anpan": lw_ap,
                "signal": sig, "signal_tip": sig_tip,
            })

    rows.sort(key=lambda r: (signal_rank(r), r.get("lights") or 0, r.get("final_pos") or 0), reverse=True)

    state_obj = {
        "update_time": now_str,
        "trade_date": trade_date,
        "sh_close": f"{idx_info['close']:.2f}",
        "sh_pct": f"{idx_info['pct']:+.2f}",
        "env": env_txt,
        "data_src": data_src_label,
        "lw_status": f"老王 {lw_kept}/{len(rows)}" if lw_kept > 0 else "待老王暗盘终审",
        "rows": rows,
    }
    render_outputs(state_obj, charts_map)

    # 推送只发通过第一道严选的标的（不推送未过关废票，避免干扰）
    actionable = [r for r in rows if r["final_pass"] or r["pending_lw"]]
    pass_list = [r for r in rows if r["final_pass"]]
    pages_url = get_pages_url()
    lines = [
        f"### 🎯 V9.8 三赛道严选 + 老王终审盯盘",
        f"> 时间：{now_str} | 上证 `{idx_info['close']:.2f}` ({idx_info['pct']:+.2f}%·**{env_txt}**) | 过终审 **{len(pass_list)}** 只 · 待老王 **{len(actionable) - len(pass_list)}** 只",
    ]
    if screen_summary:
        lines.append(f"🎯 **{screen_summary}**")
    if ocr_info:
        lines.append(f"📷 **截图识股**：新入池 {'、'.join(ocr_info.get('added', [])) or '无'}")
    if pages_url:
        lines.append(f"🌐 **[点此打开终端 → 一键去老王终审]({pages_url})**")

    if not actionable:
        lines.append("🛡️ **今日无通过 V9.8 三赛道严选的实操标的，宁缺毋滥，空仓管住手！**")
    else:
        for r in actionable[:12]:
            pos_txt = f"终审仓 `{r['final_pos']}%`" if r["final_pass"] else "待老王验真"
            lines.append(
                f"- **{r['name']}({r['code']})** [{r['v98_tag']}] **{r['signal']}**  \n"
                f"  现价 `{r['price']}`({r['change_pct']:+.2f}%) | {pos_txt} | 吸 `{r['price_xi']}` / 止 `{r['price_stop']}`  \n"
                f"  {r['signal_tip']}"
            )

    push_notifications(f"V9.8严选({trade_date}) 实操池{len(actionable)}只", "\n\n".join(lines))


if __name__ == "__main__":
    main()