import datetime
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor
import numpy as np
import pandas as pd
import requests

POOL_FILE = "stock_pool.json"
OCR_RESULT_FILE = "ocr_last_result.json"
HTML_OUT = "docs/index.html"
DATA_OUT = "docs/data.json"

DING_WEBHOOK = os.environ.get("DING_WEBHOOK", "").strip()
GITHUB_REPO = os.environ.get("GITHUB_REPOSITORY", "").strip()
BJ_TZ = datetime.timezone(datetime.timedelta(hours=8))

SESSION = requests.Session()
SESSION.headers.update({"User-Agent": "Mozilla/5.0"})

HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0">
  <title>D-WatchList 实战盯盘看板</title>
  <style>
    * { box-sizing: border-box; font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Helvetica Neue", sans-serif; }
    body { margin: 0; background: #f1f5f9; color: #1e293b; padding: 10px; }
    .wrap { max-width: 1480px; margin: 0 auto; background: #fff; border-radius: 14px; padding: 14px; box-shadow: 0 2px 12px rgba(0,0,0,0.06); }
    .top { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 10px; }
    h1 { font-size: 18px; margin: 0; }
    .meta { font-size: 12px; color: #64748b; }
    .toolbar { display: flex; flex-wrap: wrap; gap: 7px; margin-bottom: 12px; }
    .btn { border: none; border-radius: 8px; padding: 8px 11px; font-size: 13px; font-weight: 600; cursor: pointer; display: inline-flex; align-items: center; gap: 4px; text-decoration: none; }
    .btn-purple { background: #7c3aed; color: #fff; }
    .btn-primary { background: #2563eb; color: #fff; }
    .btn-amber { background: #d97706; color: #fff; }
    .btn-green { background: #059669; color: #fff; }
    .btn-teal { background: #0d9488; color: #fff; }
    .btn-red { background: #dc2626; color: #fff; }
    .btn-gray { background: #e2e8f0; color: #334155; }
    .btn-del { background: #fee2e2; color: #b91c1c; padding: 4px 8px; font-size: 12px; border-radius: 6px; border: none; cursor: pointer; }
    .btn:disabled { opacity: 0.55; cursor: not-allowed; }
    .status-bar { display: none; background: #eff6ff; border: 1px solid #bfdbfe; color: #1d4ed8; padding: 8px 12px; border-radius: 8px; font-size: 13px; margin-bottom: 10px; line-height: 1.5; }
    .status-bar.show { display: block; }
    .status-bar.err { background: #fef2f2; border-color: #fecaca; color: #b91c1c; }
    .cards { display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; margin-bottom: 12px; }
    .card { background: #f8fafc; border-radius: 10px; padding: 8px 6px; text-align: center; border: 1px solid #e2e8f0; }
    .card .num { font-size: 18px; font-weight: 700; margin-top: 2px; }
    .card .lbl { font-size: 11px; color: #64748b; }
    .c-green { color: #15803d; } .c-amber { color: #b45309; } .c-red { color: #b91c1c; }
    .table-box { overflow-x: auto; -webkit-overflow-scrolling: touch; border: 1px solid #e2e8f0; border-radius: 10px; }
    table { width: 100%; border-collapse: collapse; min-width: 1080px; font-size: 13px; }
    th, td { padding: 9px 7px; text-align: center; border-bottom: 1px solid #eef0f3; white-space: nowrap; }
    th { background: #f1f5f9; font-weight: 600; color: #334155; position: sticky; top: 0; }
    th.col-lw { background: #eef2ff; color: #3730a3; }
    th.col-tx { background: #f0f9ff; color: #0369a1; }
    td:first-child, th:first-child { position: sticky; left: 0; z-index: 1; text-align: left; padding-left: 10px; }
    th:first-child { background: #f1f5f9; z-index: 2; }
    .stk-cell { display: flex; align-items: center; gap: 7px; }
    .stk-chk { width: 16px; height: 16px; margin: 0; accent-color: #dc2626; cursor: pointer; flex-shrink: 0; }
    tr.row-green td { background: #e8f8ec; }
    tr.row-yellow td { background: #fef9db; }
    tr.row-red td { background: #fdeaea; }
    tr.row-normal td { background: #ffffff; }
    .name { font-weight: 600; color: #0f172a; }
    .code { font-size: 11px; color: #64748b; display: block; }
    .tag { font-size: 11px; color: #1d4ed8; font-weight: 600; display: block; }
    .sub { font-size: 11px; color: #64748b; display: block; }
    .up { color: #dc2626; font-weight: 600; }
    .down { color: #16a34a; font-weight: 600; }
    .badge { display: inline-block; padding: 3px 8px; border-radius: 999px; font-size: 12px; font-weight: 600; background: rgba(255,255,255,0.88); }
    .foot { margin-top: 10px; font-size: 11px; color: #94a3b8; text-align: right; line-height: 1.6; }
    .modal-bg { display: none; position: fixed; inset: 0; background: rgba(15,23,42,0.5); z-index: 99; align-items: center; justify-content: center; padding: 14px; }
    .modal-bg.show { display: flex; }
    .modal { background: #fff; border-radius: 14px; padding: 16px; width: 100%; max-width: 440px; box-shadow: 0 10px 30px rgba(0,0,0,0.2); }
    .modal h3 { margin: 0 0 8px 0; font-size: 16px; }
    .modal p { margin: 0 0 10px 0; font-size: 12px; color: #64748b; line-height: 1.5; }
    .modal textarea, .modal input[type="text"], .modal input[type="password"] { width: 100%; padding: 9px 10px; border: 1px solid #cbd5e1; border-radius: 8px; font-size: 14px; margin-bottom: 10px; }
    .chk-row { display: flex; align-items: center; gap: 8px; padding: 7px 4px; font-size: 13px; border-bottom: 1px solid #f1f5f9; }
    .chk-row input { width: 18px; height: 18px; }
    .modal-actions { display: flex; justify-content: flex-end; gap: 8px; margin-top: 12px; flex-wrap: wrap; }
  </style>
</head>
<body>
  <div class="wrap">
    <div class="top">
      <div>
        <h1>📋 V9.8 + D-WatchList 实战盯盘</h1>
        <div class="meta" id="metaLine">资金更新：-- ｜ 现价刷新：--</div>
      </div>
      <div class="meta" id="livePill" style="cursor:pointer;padding:4px 8px;background:#ecfdf5;color:#059669;border-radius:999px;font-weight:600;" onclick="toggleAutoLive()">🟢 现价15秒自动刷新</div>
    </div>

    <div class="toolbar">
      <button class="btn btn-purple" id="btnScreen" onclick="openScreenModal()">🎯 跑V9.8选股</button>
      <button class="btn btn-teal" onclick="goFetchLaowang()">⚡ 一键去老王抓数据</button>
      <button class="btn btn-primary" onclick="openAddModal()">➕ 批量加股</button>
      <button class="btn btn-red" id="btnBatchDel" onclick="openBatchDeleteModal()">🗑️ 批量删除</button>
      <button class="btn btn-green" id="btnRefreshFund" onclick="triggerCloudWatch('watch_only', '正在刷新行情与腾讯参考...')">🔄 刷新行情</button>
      <button class="btn btn-amber" onclick="triggerFilePick()">📷 截图识股</button>
      <button class="btn btn-gray" onclick="openImportModal()">📋 手动粘贴</button>
      <button class="btn btn-gray" onclick="refreshLiveQuotes(true)">⚡ 秒刷现价</button>
      <button class="btn btn-gray" id="btnBind" onclick="openPatModal()">⚙️ 绑定遥控器</button>
      <input type="file" id="ocrFileInput" accept="image/*" style="display:none" onchange="handleOcrFile(event)">
    </div>

    <div id="statusBar" class="status-bar"></div>

    <div class="cards">
      <div class="card"><div class="lbl">监控池</div><div class="num" id="cntTotal">0</div></div>
      <div class="card"><div class="lbl">共振 / 涌动</div><div class="num c-green" id="cntRes">0</div></div>
      <div class="card"><div class="lbl">明砸暗吸</div><div class="num c-amber" id="cntHid">0</div></div>
      <div class="card"><div class="lbl">诱多 / 抛压 / 溃散</div><div class="num c-red" id="cntWarn">0</div></div>
    </div>

    <div class="table-box">
      <table>
        <thead>
          <tr>
            <th>
              <div class="stk-cell">
                <input type="checkbox" class="stk-chk" id="chkAll" onchange="toggleSelectAll(this.checked)">
                <span>股票</span>
              </div>
            </th>
            <th>V9.8形态 / 分组</th>
            <th>实时现价</th>
            <th>实时涨幅</th>
            <th>换手 / 均线</th>
            <th class="col-lw">老王明盘</th>
            <th class="col-lw">老王暗盘</th>
            <th class="col-tx">腾讯参考</th>
            <th>D活跃度</th>
            <th>实战研判信号</th>
            <th>防守 / 压力位</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody id="tbody"></tbody>
      </table>
    </div>
    <div class="foot">
      标准流程：① 点「🎯 跑V9.8选股」或「➕ 批量加股」→ ② 自动/一键去老王补抓暗盘并永久保存（刷新不丢）；不想要的票可勾选后点「🗑️ 批量删除」。
    </div>
  </div>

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

  <div class="modal-bg" id="importModal">
    <div class="modal">
      <h3>📋 手动粘贴老王数据（备用）</h3>
      <p>如未自动跳回，可粘贴多行内容（每行：<code>代码,明盘,暗盘</code>）：</p>
      <textarea id="importText" rows="6" placeholder="粘贴多行 代码,明盘,暗盘 ..."></textarea>
      <div class="modal-actions">
        <button class="btn btn-gray" onclick="closeModal('importModal')">取消</button>
        <button class="btn btn-teal" onclick="applyBatchImport()">一键填入并保存</button>
      </div>
    </div>
  </div>

  <div class="modal-bg" id="screenModal">
    <div class="modal">
      <h3>🎯 手动运行 V9.8 选股并自动入池</h3>
      <p>选出后自动加入关注池，并刷新行情与参考（全程约 1 分 20 秒）：</p>
      <label class="chk-row"><input type="checkbox" id="chk3Act" checked> 条件一：命中3个关键词进攻（5~6灯）</label>
      <label class="chk-row"><input type="checkbox" id="chk2Act" checked> 条件二：命中2个关键词进攻（5~6灯）</label>
      <label class="chk-row"><input type="checkbox" id="chk3Di" checked> 条件三：命中3个关键词潜伏（3底同日）</label>
      <label class="chk-row"><input type="checkbox" id="chk2Di" checked> 条件四：命中2个关键词潜伏（2底同日）</label>
      <div class="modal-actions">
        <button class="btn btn-gray" onclick="closeModal('screenModal')">取消</button>
        <button class="btn btn-purple" onclick="submitRunScreener()">立即选股并刷新</button>
      </div>
    </div>
  </div>

  <div class="modal-bg" id="addModal">
    <div class="modal">
      <h3>➕ 批量新增股票（支持中文名或代码）</h3>
      <p>可一次输入多只，用空格、逗号或换行隔开。例如：<br><b>贵州茅台 平安银行 000001</b></p>
      <textarea id="addInput" rows="4" placeholder="输入股票名称或6位代码..."></textarea>
      <input id="addGroup" type="text" value="手动自选" placeholder="分组名称（默认：手动自选）">
      <label class="chk-row" style="border-bottom:none;">
        <input type="checkbox" id="chkAutoLwAfterAdd" checked>
        入池并刷新行情后，自动跳去老王补抓新股暗盘
      </label>
      <div class="modal-actions">
        <button class="btn btn-gray" onclick="closeModal('addModal')">取消</button>
        <button class="btn btn-primary" id="btnDoAdd" onclick="submitAddStocks()">识别并加入</button>
      </div>
    </div>
  </div>

  <div class="modal-bg" id="patModal">
    <div class="modal">
      <h3>⚙️ 绑定 GitHub 遥控钥匙（仅存本机）</h3>
      <p>粘贴你的 GitHub 个人钥匙（ghp_ 开头，已勾 repo 与 workflow）。换新浏览器（如 Via）时需重新绑定一次。</p>
      <input id="patInput" type="password" placeholder="粘贴 ghp_ 开头的遥控钥匙...">
      <div class="modal-actions">
        <button class="btn btn-gray" onclick="clearPat()">清除</button>
        <button class="btn btn-gray" onclick="closeModal('patModal')">取消</button>
        <button class="btn btn-primary" onclick="savePat()">保存钥匙</button>
      </div>
    </div>
  </div>

<script>
const REPO = "__REPO_FULL_NAME__";
const WORKFLOW_FILE = "system.yml";
const LW_CACHE_KEY = "DWL_LW_CACHE_V1";
let STATE = __INITIAL_DATA_JSON__;
let AUTO_LIVE = true;
let LIVE_TIMER = null;
let LAST_LIVE_TIME = "等待刷新";
let SELECTED_CODES = new Set();
let PENDING_DEL_CODES = [];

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
function getPat() { return (localStorage.getItem("DWL_GH_PAT") || "").trim(); }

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
  openModal("patModal");
}
function savePat() {
  const v = document.getElementById("patInput").value.trim();
  if (!v) return alert("请先粘贴 GitHub 钥匙");
  localStorage.setItem("DWL_GH_PAT", v);
  updateBindBtn();
  closeModal("patModal");
  showStatus("✅ 遥控钥匙已保存在本机！", false);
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
    showStatus("⚠️ 请先绑定 GitHub 遥控钥匙（ghp_ 开头），绑定后才能新增/删除/选股。", true);
    openPatModal();
    return false;
  }
  return true;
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

function applyLwSignalToRow(r) {
  const mpNum = parseToWan(r.lw_mingpan);
  const apNum = parseToWan(r.lw_anpan);
  if (!isNaN(apNum) && apNum > 0 && (isNaN(mpNum) || mpNum <= 0)) {
    r.signal = "🟡明砸暗吸";
    r.signal_tip = "老王数据·暗盘承接";
  } else if (!isNaN(mpNum) && mpNum > 0 && !isNaN(apNum) && apNum < 0) {
    r.signal = "⚠️明拉暗砸";
    r.signal_tip = "老王数据·表面拉升";
  } else if (!isNaN(mpNum) && mpNum > 0 && !isNaN(apNum) && apNum > 0) {
    r.signal = "🔥明暗共振";
    r.signal_tip = "老王数据·双线净入";
  }
}

function mergeCachedLaowangIntoState() {
  const cache = getLwCache();
  const rows = STATE.rows || [];
  let hasLwCnt = 0;
  let cacheChanged = false;
  rows.forEach(r => {
    const code = String(r.code).trim();
    const hasRowLw = (r.lw_mingpan !== null && r.lw_mingpan !== undefined && String(r.lw_mingpan).trim() !== "")
      || (r.lw_anpan !== null && r.lw_anpan !== undefined && String(r.lw_anpan).trim() !== "");
    if (hasRowLw) {
      cache[code] = { mp: r.lw_mingpan, ap: r.lw_anpan };
      cacheChanged = true;
      applyLwSignalToRow(r);
      hasLwCnt++;
    } else if (cache[code]) {
      r.lw_mingpan = cache[code].mp;
      r.lw_anpan = cache[code].ap;
      applyLwSignalToRow(r);
      hasLwCnt++;
    }
  });
  if (cacheChanged) saveLwCache(cache);
  if (hasLwCnt > 0 && !(STATE.fund_status || "").includes("老王")) {
    STATE.fund_status = `已保存老王 ${hasLwCnt}/${rows.length} 只`;
  }
}

function goFetchLaowang(customCodes) {
  const rows = STATE.rows || [];
  let codes = Array.isArray(customCodes) && customCodes.length
    ? customCodes.map(c => String(c).trim()).filter(Boolean)
    : rows.map(r => String(r.code).trim()).filter(Boolean);
  if (!codes.length) return alert("当前股票池为空，请先点「🎯 跑V9.8选股」或「➕ 批量加股」");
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
  const sep = path.includes("?") ? "&" : "?";
  const url = `https://api.github.com/repos/${REPO}/${path}${method === "GET" ? sep + "_=" + Date.now() : ""}`;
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

async function ghGetJsonFile(filePath) {
  const res = await ghReq(`contents/${filePath}?ref=main`);
  return { sha: res.sha, data: JSON.parse(b64ToUtf8(res.content)) };
}
async function ghPutFile(filePath, contentB64, message, sha=null) {
  const payload = { message, content: contentB64, branch: "main" };
  if (sha) payload.sha = sha;
  return await ghReq(`contents/${filePath}`, "PUT", payload);
}

// 带冲突自动重试的 JSON 文件更新（解决删除/保存时的 409 冲突报错）
async function ghUpdateJsonWithRetry(filePath, modifierFn, commitMsg) {
  for (let attempt = 0; attempt < 2; attempt++) {
    const { sha, data } = await ghGetJsonFile(filePath);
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
    await ghUpdateJsonWithRetry("docs/data.json", () => STATE, "同步看板最新状态");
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
    applyLwSignalToRow(r);
    matched++;
  });

  if (matched > 0) {
    saveLwCache(cache);
    const totalLw = rows.filter(r => r.lw_mingpan != null || r.lw_anpan != null).length;
    STATE.fund_status = `已保存老王 ${totalLw}/${rows.length} 只`;
    STATE.update_time = new Date().toTimeString().slice(0, 5);
    renderTable();
    const cloudSaved = await persistStateToGitHub();
    const tip = cloudSaved ? "并已永久保存到云端与本机（刷新不丢）" : "并已永久保存在本机（刷新不丢）";
    showStatus(`✅ ${isAuto ? "老王自动回传成功！" : "导入成功！"}本次更新 ${matched} 只股票${tip}。`, false);
  }
  return matched;
}

async function applyBatchImport() {
  const raw = document.getElementById("importText").value.trim();
  if (!raw) return alert("请先粘贴老王数据");
  const matched = await importLaowangText(raw, false);
  if (matched > 0) {
    closeModal("importModal");
  } else {
    alert("未匹配到监控池股票代码，请检查格式：代码,明盘,暗盘");
  }
}

async function receiveLaowangFromHash() {
  const h = location.hash || "";
  if (!h.includes("dwl_lw=")) return false;
  const params = new URLSearchParams(h.replace(/^#/, ""));
  const payload = params.get("dwl_lw") || "";
  try { history.replaceState(null, "", location.pathname + location.search); } catch (_) {}
  if (!payload) return false;
  const matched = await importLaowangText(payload, true);
  return matched > 0;
}

function updateSelectUI() {
  const rows = STATE.rows || [];
  const validSet = new Set(rows.map(r => String(r.code).trim()));
  for (const c of Array.from(SELECTED_CODES)) {
    if (!validSet.has(c)) SELECTED_CODES.delete(c);
  }
  const cnt = SELECTED_CODES.size;
  const btn = document.getElementById("btnBatchDel");
  if (btn) btn.textContent = cnt > 0 ? `🗑️ 批量删除(${cnt})` : "🗑️ 批量删除";
  const chkAll = document.getElementById("chkAll");
  if (chkAll) chkAll.checked = rows.length > 0 && cnt === rows.length;
}

function toggleRowSelect(code, checked) {
  const c = String(code).trim();
  if (checked) SELECTED_CODES.add(c); else SELECTED_CODES.delete(c);
  updateSelectUI();
}

function toggleSelectAll(checked) {
  const rows = STATE.rows || [];
  SELECTED_CODES.clear();
  if (checked) rows.forEach(r => SELECTED_CODES.add(String(r.code).trim()));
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
  if (!list.length) {
    showStatus("ℹ️ 请先勾选股票名称左侧的方框，再点「🗑️ 批量删除」。", false);
    return;
  }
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
  btn.disabled = true;
  btn.textContent = "删除中...";
  showStatus(`正在从关注池移出 ${delSet.size} 只股票...`, false);
  try {
    await ghUpdateJsonWithRetry(
      "stock_pool.json",
      pool => (Array.isArray(pool) ? pool.filter(x => !delSet.has(String(x.code).trim())) : []),
      `网页删除股票 ${delSet.size} 只`
    );
    STATE.rows = (STATE.rows || []).filter(r => !delSet.has(String(r.code).trim()));
    const cache = getLwCache();
    delSet.forEach(c => {
      delete cache[c];
      SELECTED_CODES.delete(c);
    });
    saveLwCache(cache);
    renderTable();
    closeModal("deleteModal");
    await persistStateToGitHub();
    showStatus(`✅ 已成功移出 ${delSet.size} 只股票并同步保存！`, false);
  } catch (e) {
    closeModal("deleteModal");
    showStatus(`❌ 删除失败：${esc(e.message)}（请检查是否已在当前浏览器点「⚙️ 绑定遥控器」且钥匙勾选了 repo 权限）`, true);
  } finally {
    btn.disabled = false;
    btn.textContent = "确认删除";
    PENDING_DEL_CODES = [];
  }
}

function getPrefix(code) {
  if (code.startsWith("6") || code.startsWith("9")) return "sh";
  if (code.startsWith("0") || code.startsWith("3")) return "sz";
  return "bj";
}
function fmtNum(val, dec=1) {
  if (val === null || val === undefined || isNaN(val)) return "-";
  const n = Number(val);
  const cls = n > 0 ? "up" : (n < 0 ? "down" : "");
  return `<span class="${cls}">${n >= 0 ? "+" : ""}${n.toFixed(dec)}</span>`;
}

function renderTable() {
  const rows = STATE.rows || [];
  let resCnt = 0, hidCnt = 0, warnCnt = 0;
  const htmlList = rows.map(r => {
    const codeStr = String(r.code).trim();
    const sig = r.signal || "🔍分歧博弈";
    let rowCls = "row-normal";
    if (sig.includes("共振") || sig.includes("涌动")) { rowCls = "row-green"; resCnt++; }
    else if (sig.includes("暗吸")) { rowCls = "row-yellow"; hidCnt++; }
    else if (sig.includes("明拉") || sig.includes("抛压") || sig.includes("溃散")) { rowCls = "row-red"; warnCnt++; }

    const chg = Number(r.change_pct || 0);
    const chgCls = chg > 0 ? "up" : (chg < 0 ? "down" : "");
    let srcTag = r.source === "manual" ? "📌手动" : ("🤖" + String(r.added_date || "").slice(5));
    if (Number(r.hit_times || 1) >= 2) srcTag += " 🔥" + r.hit_times + "选";

    const v98Cell = r.v98_tag
      ? `<span class="tag">${esc(r.v98_tag)}</span><span class="sub">${esc(r.group)} · ${esc(srcTag)}</span>`
      : `<span>${esc(r.group || "观察")}</span><span class="sub">${esc(srcTag)}</span>`;

    const defRes = (r.def_price && r.res_price)
      ? `防 ${Number(r.def_price).toFixed(2)}<span class="sub">压 ${Number(r.res_price).toFixed(2)}</span>`
      : "-";

    const txCell = (r.tx_main != null || r.tx_small != null)
      ? `主 ${fmtNum(r.tx_main, 1)}<span class="sub">小 ${fmtNum(r.tx_small, 1)}</span>`
      : `-`;

    const vwapTxt = r.vwap_tag ? `<span class="sub">${esc(r.vwap_tag)}</span>` : "";
    const sigTip = r.signal_tip ? `<span class="sub">${esc(r.signal_tip)}</span>` : "";
    const isChecked = SELECTED_CODES.has(codeStr) ? "checked" : "";

    return `<tr class="${rowCls}" data-code="${esc(codeStr)}">
      <td>
        <div class="stk-cell">
          <input type="checkbox" class="stk-chk row-chk" ${isChecked} onchange="toggleRowSelect('${esc(codeStr)}', this.checked)">
          <div><span class="name">${esc(r.name)}</span><span class="code">${esc(codeStr)}</span></div>
        </div>
      </td>
      <td>${v98Cell}</td>
      <td>${Number(r.price || 0).toFixed(2)}</td>
      <td class="${chgCls}">${chg >= 0 ? "+" : ""}${chg.toFixed(2)}%</td>
      <td>${Number(r.hsl || 0).toFixed(1)}%${vwapTxt}</td>
      <td>${fmtWanOrYi(r.lw_mingpan)}</td>
      <td>${fmtWanOrYi(r.lw_anpan)}</td>
      <td>${txCell}</td>
      <td>${r.d_active == null ? "-" : r.d_active}</td>
      <td><span class="badge">${esc(sig)}</span>${sigTip}</td>
      <td>${defRes}</td>
      <td><button class="btn-del" onclick="openSingleDeleteModal('${esc(codeStr)}','${esc(r.name)}')">删</button></td>
    </tr>`;
  });

  document.getElementById("tbody").innerHTML = htmlList.length ? htmlList.join("") : '<tr><td colspan="12">当前股票池为空，点击上方「🎯 跑V9.8选股」「➕ 批量加股」或「📷 截图识股」</td></tr>';
  document.getElementById("cntTotal").textContent = rows.length;
  document.getElementById("cntRes").textContent = resCnt;
  document.getElementById("cntHid").textContent = hidCnt;
  document.getElementById("cntWarn").textContent = warnCnt;
  document.getElementById("metaLine").textContent =
    `资金更新：${STATE.update_time || "--"}（${STATE.fund_status || ""}） ｜ 现价刷新：${LAST_LIVE_TIME}`;
  updateSelectUI();
}

function refreshLiveQuotes(manual) {
  const rows = STATE.rows || [];
  if (!rows.length) return;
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
      const sym = getPrefix(r.code) + r.code;
      const raw = window["v_" + sym];
      if (!raw) return;
      const p = raw.split("~");
      if (p.length < 40) return;
      const price = parseFloat(p[3]);
      const prev = parseFloat(p[4]);
      const hsl = parseFloat(p[38]);
      if (price > 0) {
        r.price = price;
        if (prev > 0) r.change_pct = (price - prev) / prev * 100;
        if (!isNaN(hsl)) r.hsl = hsl;
        if (p[1]) r.name = p[1];
        updated++;
      }
    });
    LAST_LIVE_TIME = new Date().toTimeString().slice(0, 8);
    renderTable();
    if (manual) showStatus(`⚡ 已秒刷 ${updated} 只股票实时现价（${LAST_LIVE_TIME}）`, false);
  };
  document.body.appendChild(sc);
}

function toggleAutoLive() {
  AUTO_LIVE = !AUTO_LIVE;
  const pill = document.getElementById("livePill");
  if (AUTO_LIVE) {
    pill.textContent = "🟢 现价15秒自动刷新";
    pill.style.background = "#ecfdf5";
    pill.style.color = "#059669";
    refreshLiveQuotes(false);
    startLiveLoop();
  } else {
    pill.textContent = "⏸ 自动刷新已暂停";
    pill.style.background = "#f1f5f9";
    pill.style.color = "#64748b";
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
  } catch (e) {
    console.log("同步data.json跳过:", e.message);
  }
}

async function triggerCloudWatch(runMode, tipMsg, extraInputs={}) {
  if (!requirePat()) return false;
  const b1 = document.getElementById("btnRefreshFund");
  const b2 = document.getElementById("btnScreen");
  b1.disabled = true; b2.disabled = true;
  showStatus("🚀 " + tipMsg, false);
  try {
    const startTs = Date.now();
    await ghReq(`actions/workflows/${WORKFLOW_FILE}/dispatches`, "POST", {
      ref: "main",
      inputs: Object.assign({ run_mode: runMode }, extraInputs)
    });
    let done = false;
    let isSuccess = false;
    for (let i = 0; i < 65; i++) {
      await new Promise(r => setTimeout(r, 4000));
      const runs = await ghReq(`actions/workflows/${WORKFLOW_FILE}/runs?per_page=1`);
      const run = (runs.workflow_runs || [])[0];
      if (!run) continue;
      if (new Date(run.created_at).getTime() < startTs - 15000) continue;
      const sec = Math.round((Date.now() - startTs) / 1000);
      if (run.status === "completed") {
        done = true;
        if (run.conclusion === "success") {
          await syncLatestDataFromGh();
          showStatus(`✅ 云端运行完成（耗时 ${sec} 秒），表格已同步最新数据！`, false);
          isSuccess = true;
        } else {
          showStatus(`⚠️ 云端任务失败（状态：${run.conclusion}），请点 GitHub Actions 查看报错日志。`, true);
        }
        break;
      } else {
        showStatus(`⏳ ${tipMsg}（已用 ${sec} 秒，状态：${run.status}）`, false);
      }
    }
    if (!done) showStatus("⏳ 云端仍在运行，稍后可刷新网页查看结果。", false);
    return isSuccess;
  } catch (e) {
    showStatus("❌ 遥控触发失败：" + e.message, true);
    return false;
  } finally {
    b1.disabled = false; b2.disabled = false;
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
  };
  if (Object.values(inputs).every(v => v === "false")) return alert("请至少勾选 1 个选股条件");
  closeModal("screenModal");
  await triggerCloudWatch("screen_and_watch", "正在全市场跑 V9.8 选股并抓取数据（约 80 秒）...", inputs);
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
    function finish() {
      clearTimeout(timer);
      const raw = String(window.v_hint || "");
      if (raw && raw !== "N") {
        const items = raw.split("^").map(x => x.split("~")).filter(p => p.length >= 3 && (p[0] === "sh" || p[0] === "sz") && /^\d{6}$/.test(p[1]));
        if (items.length) {
          const exact = items.find(p => p[1] === kw || p[2] === kw) || items[0];
          return resolve({ code: exact[1], name: exact[2] });
        }
      }
      if (/^(60|00|30)\d{4}$/.test(kw)) return resolve({ code: kw, name: kw });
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
    if (!resolved.length) return alert("未能识别有效 A 股：" + failed.join("、"));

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
    }, `网页批量新增股票 ${resolved.length} 只`);

    if (addedCodes.length > 0) {
      const failTip = failed.length ? `（未识别：${failed.join("、")}）` : "";
      const ok = await triggerCloudWatch("watch_only", `已加入 ${addedCodes.length} 只新股${failTip}，正在后台刷新基础行情...`);
      if (ok && autoLw) {
        showStatus(`✅ 新股已入池！即将自动跳转老王，只补抓这 ${addedCodes.length} 只的暗盘数据...`, false);
        setTimeout(() => goFetchLaowang(addedCodes), 800);
      }
    } else {
      showStatus("所选股票已在监控池中，无需重复添加。", false);
    }
  } catch (e) {
    showStatus("❌ 新增股票失败：" + e.message, true);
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
    await triggerCloudWatch("ocr_and_watch", "截图已上传，云端正在 OCR 识别股票并刷新数据（约 45 秒）...");
  } catch (e) {
    showStatus("❌ 截图上传失败：" + e.message, true);
  }
}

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


def safe_float(val, default=0.0):
    try:
        if val is None or val == "" or val == "-":
            return default
        f = float(val)
        return default if np.isnan(f) else f
    except Exception:
        return default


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


def get_market_prefix(code: str) -> str:
    if code.startswith(("6", "9")):
        return "sh"
    if code.startswith(("0", "3")):
        return "sz"
    return "bj"


def load_pool():
    try:
        with open(POOL_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return []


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


def fetch_qt_batch(symbols):
    if not symbols:
        return {}
    url = "https://qt.gtimg.cn/q=" + ",".join(symbols)
    out = {}
    try:
        resp = SESSION.get(url, timeout=8)
        text = resp.content.decode("gbk", errors="ignore")
    except Exception as e:
        print("[腾讯行情失败]", e, flush=True)
        return out
    for line in text.strip().splitlines():
        if '="' not in line:
            continue
        left, right = line.split('="', 1)
        sym = left.replace("v_", "").strip()
        parts = right.rstrip('";').split("~")
        if len(parts) < 48:
            continue
        price = safe_float(parts[3])
        prev_c = safe_float(parts[4])
        open_p = safe_float(parts[5])
        vol = safe_float(parts[6])
        high = safe_float(parts[33])
        low = safe_float(parts[34])
        turnover_wan = safe_float(parts[37])
        amt = turnover_wan * 10000.0
        hsl = safe_float(parts[38])
        float_mv = safe_float(parts[44])
        ts = parts[30] if len(parts) > 30 else ""
        date_str = f"{ts[:4]}-{ts[4:6]}-{ts[6:8]}" if len(ts) >= 8 and ts[:8].isdigit() else ""
        chg = ((price - prev_c) / prev_c * 100.0) if prev_c > 0 else 0.0
        vwap = amt / (vol * 100.0) if vol > 0 and amt > 0 else price
        if hsl > 0:
            capital = vol / (hsl / 100.0)
        elif float_mv > 0 and price > 0:
            capital = (float_mv * 1e8 / price) / 100.0
        else:
            capital = 1.0
        float_mv_wan = float_mv * 10000.0 if float_mv > 0 else (capital * price / 100.0)
        out[sym] = {
            "code": parts[2],
            "name": parts[1],
            "date": date_str,
            "open": open_p,
            "high": high,
            "low": low,
            "price": round(price, 2),
            "change_pct": round(chg, 2),
            "hsl": round(hsl, 2),
            "vol": vol,
            "turnover_wan": turnover_wan,
            "float_mv_wan": max(float_mv_wan, 1.0),
            "vwap": round(vwap, 3),
            "capital": max(capital, 1.0),
        }
    return out


def fetch_ff_batch(symbols):
    if not symbols:
        return {}
    url = "https://qt.gtimg.cn/q=" + ",".join(f"ff_{s}" for s in symbols)
    out = {}
    try:
        resp = SESSION.get(url, timeout=8)
        text = resp.content.decode("gbk", errors="ignore")
    except Exception:
        return out
    for line in text.strip().splitlines():
        if '="' not in line:
            continue
        left, right = line.split('="', 1)
        sym = left.replace("v_ff_", "").strip()
        parts = right.rstrip('";').split("~")
        if len(parts) < 8:
            continue
        out[sym] = {"main_net": safe_float(parts[3])}
    return out


def fetch_pk_batch(symbols):
    if not symbols:
        return {}
    url = "https://qt.gtimg.cn/q=" + ",".join(f"s_pk{s}" for s in symbols)
    out = {}
    try:
        resp = SESSION.get(url, timeout=8)
        text = resp.content.decode("gbk", errors="ignore")
    except Exception:
        return out
    for line in text.strip().splitlines():
        if '="' not in line:
            continue
        left, right = line.split('="', 1)
        sym = left.replace("v_s_pk", "").strip()
        parts = right.rstrip('";').split("~")
        if len(parts) < 4:
            continue
        out[sym] = {
            "buy_big": safe_float(parts[0]),
            "buy_small": safe_float(parts[1]),
            "sell_big": safe_float(parts[2]),
            "sell_small": safe_float(parts[3]),
        }
    return out


def fetch_kline_qq(symbol, days=30):
    urls = [
        f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={symbol},day,,,{days},qfq",
        f"https://proxy.finance.qq.com/ifzqgtimg/appstock/app/fqkline/get?param={symbol},day,,,{days},qfq",
    ]
    for url in urls:
        try:
            r = SESSION.get(url, timeout=6).json()
            rows = r.get("data", {}).get(symbol, {}).get("qfqday") or r.get("data", {}).get(symbol, {}).get("day") or []
            if rows:
                data = []
                for row in rows:
                    if len(row) < 6:
                        continue
                    o, c, h, l, v = map(safe_float, row[1:6])
                    if c > 0:
                        data.append((row[0], o, h, l, c, v))
                return pd.DataFrame(data, columns=["date", "open", "high", "low", "close", "vol"])
        except Exception:
            continue
    return pd.DataFrame()


def calc_tx_fund(rt, ff_info, pk_info):
    turnover_wan = rt["turnover_wan"]
    mingpan = None
    anpan = 0.0

    if ff_info is not None:
        mingpan = ff_info["main_net"]
    elif pk_info is not None and turnover_wan > 0:
        mingpan = (pk_info["buy_big"] - pk_info["sell_big"]) * turnover_wan

    if mingpan is None:
        return None

    if pk_info is not None and turnover_wan > 0:
        raw_anpan = (pk_info["buy_small"] - pk_info["sell_small"]) * turnover_wan
        vwap_bias = 1.15 if (rt["vwap"] > 0 and rt["price"] >= rt["vwap"]) else 0.85
        anpan = raw_anpan * (vwap_bias if raw_anpan > 0 else (2.0 - vwap_bias))

    return {
        "mingpan": round(mingpan, 1),
        "anpan": round(anpan, 1),
        "total": round(mingpan + anpan, 1),
    }


def calc_d_active(kline_df, rt, n=13):
    if kline_df is None or kline_df.empty:
        return None
    df = kline_df.copy()
    if rt["date"]:
        live = {
            "date": rt["date"], "open": rt["open"], "high": rt["high"],
            "low": rt["low"], "close": rt["price"], "vol": rt["vol"],
        }
        if df["date"].iloc[-1] == rt["date"]:
            for k, v in live.items():
                df.iloc[-1, df.columns.get_loc(k)] = v
        elif rt["date"] > df["date"].iloc[-1]:
            df = pd.concat([df, pd.DataFrame([live])], ignore_index=True)

    if len(df) < n:
        return None
    df = df.tail(n)
    close = df["close"].astype(float).values
    high = df["high"].astype(float).values
    low = df["low"].astype(float).values
    vol = df["vol"].astype(float).values

    ref_c = np.roll(close, 1)
    ref_c[0] = close[0]
    amp = ((high - low) / (ref_c + 1e-6)) * 100.0
    hsl_arr = (vol / max(rt["capital"], 1.0)) * 100.0
    d_val = np.std(amp) * 2.8 + np.mean(hsl_arr) * 1.2 + (vol[-1] / (np.mean(vol) + 1e-6)) * 0.5
    return round(float(d_val), 2)


def detect_tx_signal(tx_fund, d_active, rt):
    if not tx_fund:
        return "⚪数据缺失", "", {"total_mv_pct": None, "vwap_tag": ""}

    mp = tx_fund["mingpan"]
    ap = tx_fund["anpan"]
    tot = tx_fund["total"]
    d = d_active if d_active is not None else 0.0

    mv_wan = max(rt["float_mv_wan"], 1.0)
    amt_wan = max(rt["turnover_wan"], 1.0)
    total_mv_pct = round(tot / mv_wan * 100.0, 2)
    total_amt_pct = round(tot / amt_wan * 100.0, 1)

    price, high, vwap = rt["price"], rt["high"], rt["vwap"]
    chg = rt["change_pct"]
    above_vwap = (vwap <= 0) or (price >= vwap * 0.997)
    pullback_pct = ((high - price) / high * 100.0) if high > 0 else 0.0

    if pullback_pct >= 2.5:
        vwap_tag = f"回落{pullback_pct:.1f}%"
    elif above_vwap:
        vwap_tag = "均线上"
    else:
        vwap_tag = "均线下"

    metrics = {"total_mv_pct": total_mv_pct, "vwap_tag": vwap_tag}

    if mp > 0 and ap > 0 and (total_mv_pct >= 0.30 or total_amt_pct >= 8.0) and above_vwap and d >= 7.5:
        return "🔥主力共振", f"占额{total_amt_pct:+.0f}%·腾讯参考", metrics
    if ap > 0 and tot > 0 and above_vwap:
        return "🚀资金涌动", f"占流{total_mv_pct:+.2f}%·腾讯参考", metrics
    if mp <= 0 and ap > 0 and chg >= -3.5:
        return "🟡主力出·中小承接", f"占流{total_mv_pct:+.2f}%·腾讯参考", metrics
    if mp < 0 and ap < 0 and total_mv_pct <= -0.25:
        return "❌双线净出", f"占流{total_mv_pct:+.2f}%·腾讯参考", metrics
    if tot > 0:
        return "🔍温和净入", f"占流{total_mv_pct:+.2f}%·腾讯参考", metrics
    if tot < 0:
        return "🔍温和净出", f"占流{total_mv_pct:+.2f}%·腾讯参考", metrics
    return "🔍分歧博弈", f"占流{total_mv_pct:+.2f}%·腾讯参考", metrics


def signal_rank(sig: str) -> int:
    if "共振" in sig:
        return 7
    if "涌动" in sig:
        return 6
    if "暗吸" in sig or "承接" in sig:
        return 5
    if "净入" in sig:
        return 4
    if "博弈" in sig:
        return 3
    if "净出" in sig:
        return 2
    return 1


def render_outputs(state_obj):
    os.makedirs(os.path.dirname(HTML_OUT), exist_ok=True)
    with open(DATA_OUT, "w", encoding="utf-8") as f:
        json.dump(state_obj, f, ensure_ascii=False, indent=2)

    json_str = json.dumps(state_obj, ensure_ascii=False).replace("</", "<\\/")
    page = (
        HTML_TEMPLATE
        .replace("__REPO_FULL_NAME__", GITHUB_REPO)
        .replace("__INITIAL_DATA_JSON__", json_str)
    )
    with open(HTML_OUT, "w", encoding="utf-8") as f:
        f.write(page)
    print(f"✅ 已输出看板 {HTML_OUT} 与数据 {DATA_OUT}", flush=True)


def send_dingtalk(title: str, md_text: str):
    if not DING_WEBHOOK:
        print("ℹ️ 未配置 DING_WEBHOOK，跳过钉钉推送。", flush=True)
        return
    if "盯盘" not in md_text:
        md_text = f"【盯盘提醒】\n\n{md_text}"
    payload = {"msgtype": "markdown", "markdown": {"title": title, "text": md_text}}
    resp = requests.post(DING_WEBHOOK, json=payload, timeout=10)
    print("钉钉看板推送返回：", resp.status_code, resp.text, flush=True)


def main():
    now_bj = datetime.datetime.now(BJ_TZ)
    today_str = now_bj.strftime("%Y-%m-%d")
    now_str = now_bj.strftime("%m-%d %H:%M")

    ocr_info = pop_ocr_summary()
    idx_qt = fetch_qt_batch(["sh000001"]).get("sh000001")
    trade_date = idx_qt["date"] if idx_qt and idx_qt.get("date") else today_str
    prev_lw = load_prev_lw(trade_date)

    pool = load_pool()
    if not pool:
        render_outputs({
            "update_time": now_str, "trade_date": trade_date,
            "fund_status": "空池", "rows": [],
        })
        return

    symbols = [f"{get_market_prefix(item['code'])}{item['code']}" for item in pool]
    print(f"开始拉取 {len(symbols)} 只股票行情与腾讯参考...", flush=True)
    qt_map = fetch_qt_batch(symbols)
    ff_map = fetch_ff_batch(symbols)
    pk_map = fetch_pk_batch(symbols)

    kline_map = {}
    with ThreadPoolExecutor(max_workers=8) as ex:
        for sym, df in zip(symbols, ex.map(fetch_kline_qq, symbols)):
            kline_map[sym] = df

    rows = []
    lw_kept = 0
    for item in pool:
        code = item["code"]
        sym = f"{get_market_prefix(code)}{code}"
        rt = qt_map.get(sym)
        if not rt or rt["price"] <= 0:
            continue

        d_val = calc_d_active(kline_map.get(sym), rt)
        tx_fund = calc_tx_fund(rt, ff_map.get(sym), pk_map.get(sym))
        sig, sig_tip, metrics = detect_tx_signal(tx_fund, d_val, rt)

        lw_mp, lw_ap = prev_lw.get(code, (None, None))
        if lw_mp is not None or lw_ap is not None:
            lw_kept += 1
            mp_w = parse_lw_to_wan(lw_mp)
            ap_w = parse_lw_to_wan(lw_ap)
            if ap_w is not None and ap_w > 0 and (mp_w is None or mp_w <= 0):
                sig, sig_tip = "🟡明砸暗吸", "老王数据·暗盘承接"
            elif mp_w is not None and mp_w > 0 and ap_w is not None and ap_w < 0:
                sig, sig_tip = "⚠️明拉暗砸", "老王数据·表面拉升"
            elif mp_w is not None and mp_w > 0 and ap_w is not None and ap_w > 0:
                sig, sig_tip = "🔥明暗共振", "老王数据·双线净入"

        rows.append({
            "code": code,
            "name": rt["name"] or item.get("name", code),
            "group": item.get("group", "观察"),
            "source": item.get("source", "manual"),
            "added_date": item.get("added_date", trade_date),
            "hit_times": int(item.get("hit_times", 1)),
            "v98_tag": item.get("v98_tag", ""),
            "def_price": item.get("def_price"),
            "res_price": item.get("res_price"),
            "price": rt["price"],
            "change_pct": rt["change_pct"],
            "hsl": rt["hsl"],
            "lw_mingpan": lw_mp,
            "lw_anpan": lw_ap,
            "tx_main": tx_fund["mingpan"] if tx_fund else None,
            "tx_small": tx_fund["anpan"] if tx_fund else None,
            "sort_mv_pct": metrics["total_mv_pct"],
            "vwap_tag": metrics["vwap_tag"],
            "d_active": d_val,
            "signal": sig,
            "signal_tip": sig_tip,
        })

    rows.sort(
        key=lambda r: (signal_rank(r["signal"]), r["sort_mv_pct"] if r["sort_mv_pct"] is not None else -999.0),
        reverse=True,
    )

    fund_status = f"已保留老王 {lw_kept}/{len(rows)} 只" if lw_kept > 0 else "腾讯参考已更新"

    render_outputs({
        "update_time": now_str,
        "trade_date": trade_date,
        "fund_status": fund_status,
        "rows": rows,
    })

    key_alerts = [r for r in rows if any(k in r["signal"] for k in ["🔥", "🚀", "🟡", "❌"])]
    lines = [
        f"### 📋 D-WatchList 实战盯盘",
        f"> 时间：{now_str} | 监控 {len(rows)} 只 | 状态：**{fund_status}**",
    ]

    if ocr_info:
        add_s = "、".join(ocr_info.get("added", [])) or "无新增"
        lines.append(f"📷 **截图识股结果**：新入池 {add_s}")

    show_list = key_alerts[:10] if key_alerts else rows[:10]
    lines.append("#### 🔔 实战资金异动" if key_alerts else "#### 🔍 监控池体检（前 10 只）")

    for r in show_list:
        tag_s = f" [{r['v98_tag']}]" if r["v98_tag"] else ""
        tx_s = f"腾讯：主 `{r['tx_main']:+.1f}` / 小 `{r['tx_small']:+.1f}`" if r["tx_main"] is not None else "腾讯：`-`"
        lines.append(
            f"- **{r['name']}({r['code']})**{tag_s} **{r['signal']}**（{r['signal_tip']}）  \n"
            f"  现价 `{r['price']}`({r['change_pct']:+.2f}%·{r['vwap_tag']}) | D值 `{r['d_active']}`  \n"
            f"  {tx_s}"
        )

    pages_url = get_pages_url()
    if pages_url:
        lines.append(f"🌐 **[点此打开手机实时看板]({pages_url})**")

    send_dingtalk("D-WatchList 实战盯盘", "\n\n".join(lines))


if __name__ == "__main__":
    main()
