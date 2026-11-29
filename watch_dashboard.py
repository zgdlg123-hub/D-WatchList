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
  <title>V9.9 严格四图 + 老王暗盘 终筛终端</title>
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
    .wrap { max-width: 1580px; margin: 0 auto; background: #fff; border-radius: 14px; padding: 14px; box-shadow: 0 2px 12px rgba(0,0,0,0.06); }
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
    tr.row-blue td { background: #eff6ff; }
    tr.row-manual td { background: #f8fafc; }
    tr.row-red td { background: #fdeaea; }
    tr.row-normal td { background: #ffffff; }
    .name { font-weight: 700; color: #0f172a; }
    .code { font-size: 11px; color: #64748b; display: block; }
    .tag { font-size: 11px; color: #7e22ce; font-weight: 700; display: block; }
    .sub { font-size: 11px; color: #64748b; display: block; max-width: 220px; overflow: hidden; text-overflow: ellipsis; }
    .up { color: #dc2626; font-weight: 600; }
    .down { color: #16a34a; font-weight: 600; }
    .badge { display: inline-block; padding: 3px 8px; border-radius: 999px; font-size: 12px; font-weight: 700; background: rgba(255,255,255,0.92); }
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
    .verdict-banner { background: #161f30; border-left: 4px solid #ffd60a; border-radius: 8px; padding: 8px 10px; margin-bottom: 8px; font-size: 12.5px; line-height: 1.55; }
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
        <h1>📋 V9.9 严格四图 + 老王暗盘 终筛终端</h1>
        <div class="meta" id="metaLine">更新：-- ｜ 现价刷新：--</div>
      </div>
      <div class="meta" id="livePill" style="cursor:pointer;padding:4px 9px;background:#ecfdf5;color:#059669;border-radius:999px;font-weight:600;" onclick="toggleAutoLive()">🟢 现价15秒自动刷新</div>
    </div>

    <div class="toolbar">
      <button class="btn btn-purple" id="btnScreen" onclick="openScreenModal()">🎯 跑V9.9严格选股</button>
      <button class="btn btn-teal" onclick="goFetchLaowang()">⚡ 一键去老王验资</button>
      <button class="btn btn-green" id="btnLocalRefresh" onclick="refreshLocalFourCharts()">🔄 刷新四图(免遥控)</button>
      <button class="btn btn-primary" onclick="openAddModal()">➕ 批量加股</button>
      <button class="btn btn-gray" onclick="selectKickCandidates()">🧹 勾选待踢票</button>
      <button class="btn btn-red" id="btnBatchDel" onclick="openBatchDeleteModal()">🗑️ 批量删除</button>
      <button class="btn btn-amber" onclick="triggerFilePick()">📷 截图识股</button>
      <button class="btn btn-gray" id="btnRefreshFund" onclick="triggerCloudWatch('watch_only', '正在用云端 core_v98 重算280天全量四图...')">☁️ 云端重算</button>
      <button class="btn btn-gray" onclick="openImportModal()">📋 手动粘贴</button>
      <button class="btn btn-gray" id="btnBind" onclick="openPatModal()">⚙️ 绑定遥控器</button>
      <input type="file" id="ocrFileInput" accept="image/*" style="display:none" onchange="handleOcrFile(event)">
    </div>

    <div id="statusBar" class="status-bar"></div>

    <!-- 4 个顶部数字卡片全部可点击筛选 -->
    <div class="cards">
      <div class="card card-buy" id="cardBuy" onclick="setViewTab('buy')">
        <div class="lbl">实操可买/埋伏</div>
        <div class="num c-green" id="cntBuy">0</div>
        <div class="hint">点击只看可买</div>
      </div>
      <div class="card card-wait" id="cardWait" onclick="setViewTab('wait')">
        <div class="lbl">待老王验资</div>
        <div class="num c-blue" id="cntWait">0</div>
        <div class="hint">点击看待验资</div>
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
      <button class="vtab active" id="tabStrict" onclick="setViewTab('strict')">✅ 留池(实操+待验+自选) (<span id="tCntStrict">0</span>)</button>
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
                <span>股票（点名称看四图）</span>
              </div>
            </th>
            <th class="col-v98">严格赛道 / 行业校验</th>
            <th>现价 / 涨幅</th>
            <th>换手 / 获利%</th>
            <th class="col-lw">老王明盘</th>
            <th class="col-lw">老王暗盘</th>
            <th>终筛裁决（自选永不自动踢）</th>
            <th class="col-v98">图4指令 &amp; RS核对</th>
            <th>低吸 / 突破</th>
            <th>高抛 / 止损</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody id="tbody"></tbody>
      </table>
    </div>
    <div class="foot">
      点击上方 4 个数字卡片即可按分类秒查股票；手动添加的自选股永久免踢（仅提示风险），需删除时手动勾选或点行尾「删」。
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
        <button class="btn btn-teal" onclick="applyBatchImport()">一键填入并终筛</button>
      </div>
    </div>
  </div>

  <!-- 跑 V9.9 严格选股弹窗 -->
  <div class="modal-bg" id="screenModal">
    <div class="modal">
      <h3>🎯 运行 V9.9 严格无缩水选股</h3>
      <p>RS雷达缺真实行业直接锁阳防虚报（主+资双共振仍可进待验资）；<b>底/底启</b>完全豁免六灯（0灯也认），<b>手动自选股永久保留不删</b>：</p>
      <label class="chk-row"><input type="checkbox" id="chk3Act" checked> 条件一：3图同字（底启 / 中启 / 右侧突攻推吸）</label>
      <label class="chk-row"><input type="checkbox" id="chk2Act" checked> 条件二：2图同字（底启 / 中启 / 右侧突攻推吸）</label>
      <label class="chk-row"><input type="checkbox" id="chk3Di" checked> 条件三：3图同[底]大底苗头（0灯豁免）</label>
      <label class="chk-row"><input type="checkbox" id="chk2Di" checked> 条件四：2图同[底]大底苗头（0灯豁免）</label>
      <label class="chk-row" style="border-bottom:none;color:#b45309;font-weight:600;">
        <input type="checkbox" id="chkClearOldAuto" checked> 选股前先清空旧的自动选股（保留手动自选）
      </label>
      <div class="modal-actions">
        <button class="btn btn-gray" onclick="closeModal('screenModal')">取消</button>
        <button class="btn btn-purple" onclick="submitRunScreener()">立即严格选股</button>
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
const LW_CACHE_KEY = "DWL_LW_CACHE_V2";

let STATE = __INITIAL_DATA_JSON__;
let CHARTS_MAP = __INITIAL_CHARTS_JSON__;
let AUTO_LIVE = true;
let LIVE_TIMER = null;
let LAST_LIVE_TIME = "等待刷新";
let SELECTED_CODES = new Set();
let PENDING_DEL_CODES = [];
let ACTIVE_CHARTS = [];
let OPEN_CHART_CODE = null;
let VIEW_TAB = "strict"; // strict | buy | wait | kick | manual | all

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

// 自动提纯 GitHub 钥匙，彻底杜绝 non ISO-8859-1 请求头报错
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
    showStatus("⚠️ 该操作需要写入 GitHub，请先点「⚙️ 绑定遥控器」填入 ghp_ 钥匙。", true);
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

// 与 core_v98.py 的 combine_v98_and_laowang 1:1 严格同口径（手动自选永不自动踢）
function combineV98AndLaowang(r) {
  const isManual = (r.source === "manual");
  const mpW = parseToWan(r.lw_mingpan);
  const apW = parseToWan(r.lw_anpan);
  const hasLw = !isNaN(mpW) || !isNaN(apW);
  const mp = hasLw ? (isNaN(mpW) ? 0 : mpW) : 0;
  const ap = hasLw ? (isNaN(apW) ? 0 : apW) : 0;
  const lwRes = hasLw && mp > 0 && ap > 0;
  const lwXi = hasLw && ap > 0 && mp <= 0;
  const lwTrap = hasLw && mp > 0 && ap < 0;

  if (r.has_fatal_risk) {
    if (isManual) {
      return ["📌 自选保留·风控预警", "手动自选不自动踢｜触发破/炸/雷/落/阴/撤，注意防险", true, 0];
    }
    return ["❌ 踢出·风控排雷", "触发破/炸/雷/落/阴/撤，无条件淘汰", false, 0];
  }

  const pt = r.pool_type || "DIAG";
  if (pt !== "BOTTOM_START" && pt !== "MID_START" && pt !== "RIGHT" && pt !== "BOTTOM_SEED") {
    const tip = r.blocked_reason || "未通过多图严格共振验证";
    if (isManual) {
      if (lwRes || lwXi) {
        const lwTxt = lwRes ? "老王明暗双入" : "老王明砸暗吸";
        return ["📌 自选保留·暗盘观察", `手动自选不自动踢｜未过共振但${lwTxt}，继续盯盘`, true, 0];
      }
      if (lwTrap) {
        return ["📌 自选保留·防诱多", "手动自选不自动踢｜未过共振且老王明拉暗砸，防回落", true, 0];
      }
      return ["📌 自选保留·观望体检", `手动自选不自动踢｜${tip}`, true, 0];
    }
    return ["❌ 踢出·未过共振", `${tip}，不进入实操池`, false, 0];
  }

  const hitCnt = Number(r.hit_cnt || 0);
  const lights = Number(r.lights || 0);
  const basePos = Number(r.pos_pct || 0);
  const tag = r.hit_word || pt;

  if (!hasLw) {
    if (pt === "BOTTOM_START") return ["⏳ 待老王验资·底启", `${hitCnt}图同[底启](0灯豁免)·需暗盘>0才可买`, true, 0];
    if (pt === "BOTTOM_SEED") return ["⏳ 待老王验资·底", `${hitCnt}图同[底](0灯豁免)·需暗吸确认防飞刀`, true, 0];
    if (pt === "MID_START") return ["⏳ 待老王验资·中启", `${hitCnt}图同[中启]+锁全过·需老王验资防派发`, true, 0];
    return [`⏳ 待老王验资·${tag}`, `${hitCnt}图同[${tag}](${lights}灯)·点去老王终审`, true, 0];
  }

  if (pt === "BOTTOM_SEED") {
    if (lwXi || lwRes) {
      const mode = lwRes ? "明暗双入" : "明砸暗吸";
      return ["🟡 留池埋伏·底+暗吸", `${hitCnt}图同[底] + 老王${mode}，轻仓10%/等底启`, true, 10];
    }
    if (isManual) {
      const msg = lwTrap ? "老王明拉暗砸防二次探底" : "老王双线净出无吸筹";
      return ["📌 自选保留·底待资金", `手动自选不自动踢｜${msg}，暂不加仓`, true, 0];
    }
    if (lwTrap) return ["❌ 踢出·假底诱多", "老王明拉暗砸，防二次探底直接淘汰", false, 0];
    return ["❌ 踢出·底无真资", "老王双线净出无吸筹，严防接飞刀", false, 0];
  }

  if (pt === "BOTTOM_START") {
    if (lwRes || lwXi) {
      const mode = lwRes ? "明暗共振" : "明砸暗吸";
      const p = hitCnt >= 3 ? 15 : 10;
      return [`✅ 实操可买·底启(${p}%)`, `${hitCnt}图[底启](免六灯) + 老王${mode}，破今低必撤`, true, p];
    }
    if (isManual) {
      const msg = lwTrap ? "底部拉阳但老王明拉暗砸" : "老王双线净出无真金点火";
      return ["📌 自选保留·底启背离", `手动自选不自动踢｜${msg}，暂不追`, true, 0];
    }
    if (lwTrap) return ["❌ 踢出·底部诱多", "底部拉阳但老王明拉暗砸，防一日游假启", false, 0];
    return ["❌ 踢出·假启无资", "老王双线净出无真金点火，淘汰", false, 0];
  }

  if (pt === "MID_START") {
    if (lwRes) {
      const p = Math.min(Math.max(basePos, 15), 20);
      return [`🔥 实操优选·中启(${p}%)`, `${hitCnt}图[中启] + 老王明暗双入`, true, p];
    }
    if (lwXi) return ["✅ 实操可买·中启(15%)", `${hitCnt}图[中启] + 老王暗吸承接`, true, 15];
    if (isManual) {
      const msg = lwTrap ? "中部再启遇老王明拉暗砸" : "老王双线净出无承接";
      return ["📌 自选保留·中部背离", `手动自选不自动踢｜${msg}，勿追高`, true, 0];
    }
    if (lwTrap) return ["❌ 踢出·中部派发", "中部再启遇老王明拉暗砸，坚决不接盘", false, 0];
    return ["❌ 踢出·中部无资", "老王双线净出，中部无承接淘汰", false, 0];
  }

  if (lwRes) {
    const p = Math.min(Math.max(basePos, 15), 25);
    return [`🔥 满血共振·${tag}(${p}%)`, `${hitCnt}图[${tag}](${lights}灯) + 老王明暗双入`, true, p];
  }
  if (lwXi) {
    const p = Math.min(Math.max(basePos, 10), 20);
    return [`✅ 暗吸共振·${tag}(${p}%)`, `${hitCnt}图[${tag}](${lights}灯) + 老王明砸暗吸`, true, p];
  }
  if (isManual) {
    const msg = lwTrap ? "形态好看但老王明拉暗砸" : "老王双线净出";
    return ["📌 自选保留·资金背离", `手动自选不自动踢｜${msg}，注意减仓防套`, true, 0];
  }
  if (lwTrap) return ["❌ 踢出·高位诱多", "形态好看但老王明拉暗砸，严防追高被套", false, 0];
  return ["❌ 踢出·资金背离", "技术达标但老王双线净出，淘汰", false, 0];
}

function applyCombinedVerdict(r) {
  const [sig, tip, keep, finalPos] = combineV98AndLaowang(r);
  r.signal = sig;
  r.signal_tip = tip;
  r.lw_keep = keep;
  r.final_pos = finalPos;
}

function signalRankJs(sig) {
  const s = String(sig || "");
  if (s.includes("🔥")) return 9;
  if (s.includes("✅")) return 8;
  if (s.includes("🟡")) return 7;
  if (s.includes("⏳")) return 6;
  if (s.includes("📌")) return 5;
  return 1;
}

function sortStateRows() {
  if (!Array.isArray(STATE.rows)) return;
  STATE.rows.sort((a, b) => {
    const ka = a.lw_keep ? 1 : 0, kb = b.lw_keep ? 1 : 0;
    if (kb !== ka) return kb - ka;
    const ra = signalRankJs(a.signal), rb = signalRankJs(b.signal);
    if (rb !== ra) return rb - ra;
    const ha = Number(a.hit_cnt || 0), hb = Number(b.hit_cnt || 0);
    if (hb !== ha) return hb - ha;
    const pa = Number(a.final_pos || 0), pb = Number(b.final_pos || 0);
    if (pb !== pa) return pb - pa;
    return Number(b.lights || 0) - Number(a.lights || 0);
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
  if (cacheChanged) saveLwCache(cache);
  if (hasLwCnt > 0) STATE.lw_status = `老王 ${hasLwCnt}/${rows.length}`;
  sortStateRows();
}

function isRowBuy(r) {
  const s = r.signal || "";
  return s.includes("🔥") || s.includes("✅") || s.includes("🟡");
}
function isRowWait(r) {
  return (r.signal || "").includes("⏳");
}
function isRowKick(r) {
  return (r.signal || "").includes("❌");
}

function updateFilterHighlights() {
  const cardMap = { buy: "cardBuy", wait: "cardWait", kick: "cardKick", all: "cardAll" };
  Object.entries(cardMap).forEach(([k, id]) => {
    const el = document.getElementById(id);
    if (el) el.classList.toggle("active", VIEW_TAB === k);
  });
  const tabMap = { strict: "tabStrict", manual: "tabManual", all: "tabAll" };
  Object.entries(tabMap).forEach(([k, id]) => {
    const el = document.getElementById(id);
    if (el) el.classList.toggle("active", VIEW_TAB === k);
  });
}

function setViewTab(tab) {
  VIEW_TAB = tab;
  updateFilterHighlights();
  renderTable();
}

function getVisibleRows() {
  const rows = STATE.rows || [];
  if (VIEW_TAB === "buy") return rows.filter(isRowBuy);
  if (VIEW_TAB === "wait") return rows.filter(isRowWait);
  if (VIEW_TAB === "kick") return rows.filter(isRowKick);
  if (VIEW_TAB === "manual") return rows.filter(r => r.source === "manual");
  if (VIEW_TAB === "strict") return rows.filter(r => r.lw_keep === true);
  return rows;
}

// 免遥控本地秒刷四图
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
  const byName = wfs.find(w => /V9\.8|V9\.9|选股|盯盘/i.test(w.name || ""));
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
    await ghUpdateJsonWithRetry("docs/data.json", () => STATE, "同步看板最新状态", {});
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
    sortStateRows();
    const totalLw = rows.filter(r => r.lw_mingpan != null || r.lw_anpan != null).length;
    const kickCnt = rows.filter(isRowKick).length;
    const buyCnt = rows.filter(isRowBuy).length;
    STATE.lw_status = `老王 ${totalLw}/${rows.length}`;
    STATE.update_time = new Date().toTimeString().slice(0, 5);
    renderTable();
    const cloudSaved = await persistStateToGitHub();
    const tip = cloudSaved ? "并已永久保存到云端与本机" : "并已永久保存在本机";
    const kickHint = kickCnt > 0 ? ` 筛出 ${kickCnt} 只待踢票（点「老王不合/待踢」卡片或「🧹 勾选待踢票」清理）。` : "";
    showStatus(`✅ ${isAuto ? "老王终筛完成！" : "导入并终筛完成！"}更新 ${matched} 只（实操可买/埋伏 ${buyCnt} 只）${tip}。${kickHint}`, false);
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

// 勾选与一键踢票（手动自选永不自动勾选）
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
    if (isRowKick(r) && r.source !== "manual") SELECTED_CODES.add(String(r.code).trim());
  });
  if (SELECTED_CODES.size > 0) {
    VIEW_TAB = "kick";
    updateFilterHighlights();
    renderTable();
    showStatus(`🧹 已自动勾选 ${SELECTED_CODES.size} 只待踢淘汰票（手动自选已全程保护未勾选），核对后点「🗑️ 批量删除」即可清理。`, false);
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
  const hyStatus = s.hy_ok ? `${esc(s.hy_name)} · 超板${s.alpha_hy >= 0 ? "+" : ""}${s.alpha_hy}%` : "缺真实行业(RS阳已锁)";

  document.getElementById("chartSheet").innerHTML = `
    <div class="cs-head">
      <div>
        <div class="cs-title">${esc(s.code)} ${esc(s.name)} <span style="color:${pctColor};margin-left:6px;">${Number(s.price||0).toFixed(2)} (${pct>=0?'+':''}${pct.toFixed(2)}%)</span></div>
        <div class="cs-sub">${hyStatus}｜${s.mv || "-"}亿｜${esc(s.v98_tag || "")}｜${esc(s.data_src || "")}</div>
      </div>
      <button class="cs-close" onclick="closeChartModal()">关闭 ✕</button>
    </div>
    <div class="verdict-banner">
      <div><b>终筛裁决：${esc(s.signal)}</b>（${esc(s.signal_tip)}）</div>
      <div style="margin-top:4px;color:#cbd5e1;">${lwLine} ｜ 命中：${esc(s.hit_charts || "-")} ｜ RS盘 ${s.rs_pan ?? "-"} / RS板 ${s.rs_hy ?? "-"} / 60日涨 ${s.gain60 ?? "-"}%</div>
    </div>
    <div class="kv-grid">
      <div class="kv"><div class="k">终审仓位</div><div class="v" style="color:#ffd60a">${s.final_pos || 0}%</div></div>
      <div class="kv"><div class="k">低吸 / 突破</div><div class="v" style="color:#64d2ff">${s.price_xi || "-"} / ${s.price_bo || "-"}</div></div>
      <div class="kv"><div class="k">高抛 / 止损</div><div class="v" style="color:#ff8a80">${s.price_sell || "-"} / ${s.price_stop || "-"}</div></div>
      <div class="kv"><div class="k">获利% / 盈亏比</div><div class="v" style="color:#fff">${s.winner ?? "-"}% / ${s.rr ?? "-"}</div></div>
    </div>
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
      <div class="pane-txt" style="color:#ffd60a"><b>图4·RS风控雷达(严格)：</b>${esc(s.c4_top || "-")}</div>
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
    c4.setOption({
      backgroundColor: "#0b0e14", animation: false, grid, tooltip: { trigger: "axis" },
      xAxis: { type: "category", data: d.dates, axisLabel: { color: "#6e7681", fontSize: 10 } },
      yAxis: { min: -7, max: 7, splitLine: { lineStyle: { color: "#1b2230" } }, axisLabel: { show: false } },
      series: [
        { name: "积极信号", type: "bar", stack: "r", data: d.c4_pos, label: { show: true, position: "top", formatter: p => p.data.lbl || "", color: "#ffd60a", fontSize: 10, fontWeight: "bold" } },
        { name: "风控排雷", type: "bar", stack: "r", data: d.c4_neg, label: { show: true, position: "bottom", formatter: p => p.data.lbl || "", color: "#00d966", fontSize: 10, fontWeight: "bold" } },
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
  let buyCnt = 0, waitCnt = 0, kickCnt = 0, strictCnt = 0, manualCnt = 0;
  allRows.forEach(r => {
    if (r.lw_keep === true) strictCnt++;
    if (r.source === "manual") manualCnt++;
    if (isRowBuy(r)) buyCnt++;
    else if (isRowWait(r)) waitCnt++;
    else if (isRowKick(r)) kickCnt++;
  });

  const visRows = getVisibleRows();
  const htmlList = visRows.map(r => {
    const codeStr = String(r.code).trim();
    const sig = r.signal || "❌ 踢出·未过共振";
    let rowCls = "row-normal";
    if (sig.includes("🔥") || sig.includes("✅")) rowCls = "row-green";
    else if (sig.includes("🟡")) rowCls = "row-yellow";
    else if (sig.includes("⏳")) rowCls = "row-blue";
    else if (sig.includes("📌")) rowCls = "row-manual";
    else if (sig.includes("❌")) rowCls = "row-red";

    const chg = Number(r.change_pct || 0);
    const chgCls = chg > 0 ? "up" : (chg < 0 ? "down" : "");
    const srcTag = r.source === "manual" ? "📌手动" : ("🤖" + String(r.added_date || "").slice(5));
    const hySub = r.hy_ok ? `${r.hy_name}·超板${r.alpha_hy >= 0 ? "+" : ""}${r.alpha_hy}%` : "缺行业(RS已锁)";

    const v98Cell = `<span class="tag">${esc(r.v98_tag || "-")}</span><span class="sub">${esc(hySub)} · ${esc(srcTag)}</span>`;
    const priceCell = `<b>${Number(r.price || 0).toFixed(2)}</b><span class="sub ${chgCls}">${chg >= 0 ? "+" : ""}${chg.toFixed(2)}%</span>`;
    const turnCell = `${Number(r.hsl || 0).toFixed(1)}%<span class="sub">获利 ${r.winner != null ? r.winner + "%" : "-"}</span>`;
    const buyPair = (r.price_xi || r.price_bo) ? `吸 ${r.price_xi || "-"}<span class="sub">破 ${r.price_bo || "-"}</span>` : "-";
    const sellPair = (r.price_sell || r.price_stop) ? `抛 ${r.price_sell || "-"}<span class="sub">止 ${r.price_stop || "-"}</span>` : "-";
    const cmdCell = `<span style="font-weight:600;">${esc((r.c4_top || "-").slice(0, 20))}</span><span class="sub">RS盘${r.rs_pan ?? "-"} · 60日${r.gain60 ?? "-"}%</span>`;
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

  const emptyMap = {
    buy: "当前暂无【实操可买/埋伏】标的（可点「待老王验资」或点「⚡ 一键去老王验资」）",
    wait: "当前没有【待老王验资】的股票",
    kick: "当前没有【老王不合/待踢】的淘汰股票",
    manual: "当前还没有手动添加的自选股（点上方「➕ 批量加股」添加）",
    strict: "当前无留池标的（点「🎯 跑V9.9严格选股」或「➕ 批量加股」）",
    all: "当前股票池为空，点上方「🎯 跑V9.9严格选股」或「➕ 批量加股」",
  };
  const emptyTip = emptyMap[VIEW_TAB] || emptyMap.all;

  document.getElementById("tbody").innerHTML = htmlList.length ? htmlList.join("") : `<tr><td colspan="11" style="padding:24px;color:#64748b;">${emptyTip}</td></tr>`;
  document.getElementById("cntBuy").textContent = buyCnt;
  document.getElementById("cntWait").textContent = waitCnt;
  document.getElementById("cntKick").textContent = kickCnt;
  document.getElementById("cntTotal").textContent = allRows.length;
  document.getElementById("tCntStrict").textContent = strictCnt;
  document.getElementById("tCntManual").textContent = manualCnt;
  document.getElementById("tCntAll").textContent = allRows.length;
  document.getElementById("metaLine").textContent =
    `上证 ${STATE.sh_close || "--"} (${STATE.sh_pct || "--"}%·${STATE.env || "--"}) ｜ ${STATE.data_src || ""} ｜ 行业覆盖 ${STATE.hy_cover || "--"} ｜ ${STATE.lw_status || "待抓老王"} ｜ 现价：${LAST_LIVE_TIME}`;
  updateFilterHighlights();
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
    LAST_LIVE_TIME = new Date().toTimeString().slice(0, 8);
    renderTable();
    if (OPEN_CHART_CODE) openFourCharts(OPEN_CHART_CODE);
    if (manual) showStatus(`✅ 免遥控刷新完成：已同步 ${updated} 只股票最新现价、当日 K 线与终筛裁决（${LAST_LIVE_TIME}）`, false);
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
          showStatus(`✅ 云端 V9.9 严格引擎完成（耗时 ${sec} 秒），四联图与表格已同步！`, false);
          isSuccess = true;
        } else {
          showStatus(`⚠️ 云端任务失败（${run.conclusion}），请查看 GitHub Actions 日志。`, true);
        }
        break;
      } else {
        showStatus(`⏳ ${tipMsg}（已用 ${sec} 秒，状态：${run.status}）`, false);
      }
    }
    if (!done) showStatus("⏳ 云端仍在运行，稍后点「🔄 刷新四图(免遥控)」即可看到最新结果。", false);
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
  await triggerCloudWatch("screen_and_watch", "正在用 V9.9 严格引擎扫全主板并生成四联图（约 90 秒）...", inputs);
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
          // 若原为自动选股，手动再加一次直接升级为永久免踢的手动自选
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
    await triggerCloudWatch("ocr_and_watch", "截图已上传，云端正在 OCR 识别股票并算四图（约 45 秒）...");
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

FATAL_RISK_CODES = {1, 2, 3, 4, 5, 6, 7, 8, 13, 14, 26}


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


def normalize_pool_type(res):
    """兼容 V9.9 分轨字段"""
    pt = res.get("pool_type") or res.get("pool") or "DIAG"
    if pt in ("BOTTOM_START", "MID_START", "RIGHT", "BOTTOM_SEED", "DIAG"):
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
        pool = [x for x in pool if x.get("source") == "manual"]

    by_code = {str(x.get("code", "")).strip(): x for x in pool}
    new_add = []
    grp_map = {
        "BOTTOM_START": "V9.9底启",
        "MID_START": "V9.9中启",
        "RIGHT": "V9.9右侧",
        "BOTTOM_SEED": "V9.9大底",
    }

    for s in screen_items:
        code = str(s["code"]).strip()
        pt = normalize_pool_type(s)
        grp = grp_map.get(pt, "V9.9严格")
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


def signal_rank(sig: str) -> int:
    if "🔥" in sig:
        return 9
    if "✅" in sig:
        return 8
    if "🟡" in sig:
        return 7
    if "⏳" in sig:
        return 6
    if "📌" in sig:
        return 5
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
    print(f"✅ 已生成 V9.9 严格终端 {HTML_OUT}、{DATA_OUT} 与 {CHARTS_OUT}", flush=True)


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
        pool = merge_screener_into_pool(pool, picked, trade_date, clear_old_auto=CLEAR_OLD_AUTO)
        screen_summary = f"严格选股入池：启动/右侧 {len(active_list)} 只（取前{min(15,len(active_list))}） / 大底苗头 {len(di_list)} 只（取前{min(10,len(di_list))}）"
        print(screen_summary, flush=True)

    if not pool:
        render_outputs({
            "update_time": now_str, "trade_date": trade_date,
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
        print(f"使用 core_v98 严格计算池内 {len(need_calc)} 只股票四联图...", flush=True)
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
    hy_ok_cnt = 0
    data_src_label = idx_info["src"]

    for item in pool:
        code = str(item["code"]).strip()
        sym = v98.code_to_symbol(code)
        rt = qt_map.get(sym)
        res = precomputed.get(code)
        if not rt and not res:
            continue

        is_manual = (item.get("source") == "manual")
        lw_mp, lw_ap = prev_lw.get(code, (None, None))
        if lw_mp is not None or lw_ap is not None:
            lw_kept += 1
        mp_w = parse_lw_to_wan(lw_mp)
        ap_w = parse_lw_to_wan(lw_ap)

        if res:
            data_src_label = res.get("data_src", data_src_label)
            if res.get("hy_ok"):
                hy_ok_cnt += 1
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

            # 直接调用 core_v98 唯一终筛裁决大脑（手动自选永不自动踢）
            sig, sig_tip, lw_keep, final_pos = v98.combine_v98_and_laowang(
                pt, hit_word, hit_cnt, lights, pos_pct, has_risk, blocked_reason, mp_w, ap_w, is_manual=is_manual
            )

            rows.append({
                "code": code,
                "name": res["name"],
                "group": item.get("group", "观察"),
                "source": item.get("source", "manual"),
                "added_date": item.get("added_date", trade_date),
                "hit_times": int(item.get("hit_times", 1)),
                "pool_type": pt,
                "v98_tag": res.get("v98_tag", ""),
                "hit_cnt": hit_cnt,
                "hit_word": hit_word,
                "hit_charts": res.get("hit_charts", "单票全检"),
                "hy_name": res.get("hy_name", "缺失"),
                "hy_ok": bool(res.get("hy_ok", False)),
                "data_src": res.get("data_src", data_src_label),
                "mv": res.get("mv"),
                "price": res.get("close"),
                "change_pct": res.get("pct"),
                "hsl": res.get("turn"),
                "winner": res.get("winner"),
                "scr": res.get("scr"),
                "lights": lights,
                "rr": res.get("rr"),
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
            fb_sig = "📌 自选保留·数据不足" if is_manual else "❌ 踢出·未过共振"
            fb_tip = "手动自选不自动踢｜K线不足60日或非主板" if is_manual else "K线不足60日或非主板"
            rows.append({
                "code": code,
                "name": rt["name"] or item.get("name", code),
                "group": item.get("group", "观察"),
                "source": item.get("source", "manual"),
                "added_date": item.get("added_date", trade_date),
                "hit_times": int(item.get("hit_times", 1)),
                "pool_type": "DIAG",
                "v98_tag": "次新/非主板",
                "hit_cnt": 0, "hit_word": "", "hit_charts": "基础行情",
                "hy_name": "缺失", "hy_ok": False, "data_src": "基础快照",
                "mv": round(rt["float_mv"], 0),
                "price": round(rt["close"], 2),
                "change_pct": round(chg, 2),
                "hsl": round(rt["turnover"], 1),
                "winner": None, "scr": None, "lights": 0, "rr": None,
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

    rows.sort(
        key=lambda r: (
            1 if r.get("lw_keep") else 0,
            signal_rank(r.get("signal", "")),
            r.get("hit_cnt") or 0,
            r.get("final_pos") or 0,
            r.get("lights") or 0,
        ),
        reverse=True,
    )

    state_obj = {
        "update_time": now_str,
        "trade_date": trade_date,
        "sh_close": f"{idx_info['close']:.2f}",
        "sh_pct": f"{idx_info['pct']:+.2f}",
        "env": env_txt,
        "data_src": data_src_label,
        "hy_cover": f"{hy_ok_cnt}/{len(rows)}",
        "lw_status": f"老王 {lw_kept}/{len(rows)}" if lw_kept > 0 else "待抓老王",
        "rows": rows,
    }
    render_outputs(state_obj, charts_map)

    strict_rows = [r for r in rows if r.get("lw_keep")]
    pages_url = get_pages_url()
    lines = [
        f"### 📋 V9.9 严格四图 + 老王终筛终端",
        f"> 时间：{now_str} | 上证 `{idx_info['close']:.2f}` ({idx_info['pct']:+.2f}%·**{env_txt}**) | 留池 **{len(strict_rows)}/{len(rows)}** 只 | 行业覆盖 `{hy_ok_cnt}/{len(rows)}`",
    ]
    if screen_summary:
        lines.append(f"🎯 **{screen_summary}**")
    if ocr_info:
        lines.append(f"📷 **截图识股**：新入池 {'、'.join(ocr_info.get('added', [])) or '无'}")
    if pages_url:
        lines.append(f"🌐 **[点此打开 V9.9 终筛终端（去老王验资）]({pages_url})**")

    show_list = strict_rows[:12] if strict_rows else rows[:8]
    if not strict_rows:
        lines.append("ℹ️ 今日无通过严格多图验证的标的，宁缺毋滥，空仓等待。")
    for r in show_list:
        lines.append(
            f"- **{r['name']}({r['code']})** [{r['v98_tag']}] **{r['signal']}**  \n"
            f"  现价 `{r['price']}`({r['change_pct']:+.2f}%) | 终审仓位 `{r['final_pos']}%` | 吸 `{r['price_xi']}` / 止 `{r['price_stop']}`  \n"
            f"  {r['c4_top']}"
        )

    push_notifications(f"V9.9终筛({trade_date}) 留池{len(strict_rows)}/{len(rows)}只", "\n\n".join(lines))


if __name__ == "__main__":
    main()