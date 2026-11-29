import datetime
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
import numpy as np
import pandas as pd
import requests

POOL_FILE = "stock_pool.json"
OCR_RESULT_FILE = "ocr_last_result.json"
HTML_OUT = "docs/index.html"
DATA_OUT = "docs/data.json"

DING_WEBHOOK = os.environ.get("DING_WEBHOOK", "").strip()
OSSEC_TOKEN = os.environ.get("OSSEC_TOKEN", "").strip()
OSSEC_COOKIE = os.environ.get("OSSEC_COOKIE", "").strip()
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
    .alert-expired { display: none; background: #fef2f2; border: 1px solid #fca5a5; color: #b91c1c; padding: 10px 12px; border-radius: 10px; font-size: 13px; margin-bottom: 10px; line-height: 1.5; }
    .alert-expired.show { display: block; }
    .toolbar { display: flex; flex-wrap: wrap; gap: 7px; margin-bottom: 12px; }
    .btn { border: none; border-radius: 8px; padding: 8px 11px; font-size: 13px; font-weight: 600; cursor: pointer; display: inline-flex; align-items: center; gap: 4px; text-decoration: none; }
    .btn-purple { background: #7c3aed; color: #fff; }
    .btn-primary { background: #2563eb; color: #fff; }
    .btn-amber { background: #d97706; color: #fff; }
    .btn-green { background: #059669; color: #fff; }
    .btn-teal { background: #0d9488; color: #fff; }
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
    table { width: 100%; border-collapse: collapse; min-width: 1120px; font-size: 13px; }
    th, td { padding: 9px 7px; text-align: center; border-bottom: 1px solid #eef0f3; white-space: nowrap; }
    th { background: #f1f5f9; font-weight: 600; color: #334155; position: sticky; top: 0; }
    th.col-lw { background: #eef2ff; color: #3730a3; }
    th.col-tx { background: #f0f9ff; color: #0369a1; }
    td:first-child, th:first-child { position: sticky; left: 0; z-index: 1; text-align: left; padding-left: 10px; }
    th:first-child { background: #f1f5f9; z-index: 2; }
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
        <h1>📋 V9.8 + D-WatchList 双源实战盯盘</h1>
        <div class="meta" id="metaLine">资金更新：-- ｜ 现价刷新：--</div>
      </div>
      <div class="meta" id="livePill" style="cursor:pointer;padding:4px 8px;background:#ecfdf5;color:#059669;border-radius:999px;font-weight:600;" onclick="toggleAutoLive()">🟢 现价15秒自动刷新</div>
    </div>

    <div id="expiredBanner" class="alert-expired"></div>

    <div class="toolbar">
      <button class="btn btn-purple" id="btnScreen" onclick="openScreenModal()">🎯 跑V9.8选股</button>
      <button class="btn btn-teal" id="btnLwLogin" onclick="openLwModal()">🔑 老王登录/Token</button>
      <button class="btn btn-green" id="btnRefreshFund" onclick="fetchAllFundsNow(true)">🔄 刷新明暗盘</button>
      <button class="btn btn-primary" onclick="openAddModal()">➕ 加股(名/码)</button>
      <button class="btn btn-amber" onclick="triggerFilePick()">📷 截图识股</button>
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
            <th>股票</th>
            <th>V9.8形态 / 分组</th>
            <th>实时现价</th>
            <th>实时涨幅</th>
            <th>换手 / 均线</th>
            <th class="col-lw">老王明盘(万)</th>
            <th class="col-lw">老王暗盘 / 30分</th>
            <th class="col-lw">老王总资 / 占流</th>
            <th class="col-tx">腾讯参考(万)</th>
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
      点击「🔑 老王登录/Token」可直达登录老王量化并保存本机 Token；点「🔄 刷新明暗盘」优先尝试本机直拉老王数据，同时可唤醒云端同步；现价每 15 秒自动跳动。
    </div>
  </div>

  <!-- 老王登录与 Token 弹窗 -->
  <div class="modal-bg" id="lwModal">
    <div class="modal">
      <h3>🔑 老王量化登录与 Token 设置</h3>
      <p>
        1. 先点下方「去登录老王」打开登录页完成登录；<br>
        2. 登录后在老王页面里复制你的 32 位 <b>token</b> 粘贴到下方（仅存本机），点「保存并试拉明暗盘」。
      </p>
      <input id="lwTokenInput" type="text" placeholder="粘贴老王 32 位 token...">
      <div class="modal-actions">
        <a class="btn btn-amber" href="https://stock.ossec.cn/tools" target="_blank" rel="noopener">🌐 去登录老王</a>
        <button class="btn btn-gray" onclick="clearLwToken()">清除</button>
        <button class="btn btn-gray" onclick="closeModal('lwModal')">取消</button>
        <button class="btn btn-teal" onclick="saveLwTokenAndTest()">保存并试拉明暗盘</button>
      </div>
    </div>
  </div>

  <!-- 跑 V9.8 选股弹窗 -->
  <div class="modal-bg" id="screenModal">
    <div class="modal">
      <h3>🎯 手动运行 V9.8 选股并自动入池</h3>
      <p>选出后自动加入关注池，并立即抓取双源资金（全程约 1 分 20 秒，完成后本页自动刷新）：</p>
      <label class="chk-row"><input type="checkbox" id="chk3Act" checked> 条件一：命中3个关键词进攻（5~6灯）</label>
      <label class="chk-row"><input type="checkbox" id="chk2Act" checked> 条件二：命中2个关键词进攻（5~6灯）</label>
      <label class="chk-row"><input type="checkbox" id="chk3Di" checked> 条件三：命中3个关键词潜伏（3底同日）</label>
      <label class="chk-row"><input type="checkbox" id="chk2Di" checked> 条件四：命中2个关键词潜伏（2底同日）</label>
      <div class="modal-actions">
        <button class="btn btn-gray" onclick="closeModal('screenModal')">取消</button>
        <button class="btn btn-purple" onclick="submitRunScreener()">立即选股并刷暗盘</button>
      </div>
    </div>
  </div>

  <!-- 新增股票弹窗 -->
  <div class="modal-bg" id="addModal">
    <div class="modal">
      <h3>➕ 新增股票（支持中文名或代码）</h3>
      <p>可一次输入多只，用空格、逗号或换行隔开。例如：<br><b>贵州茅台 平安银行 000001</b></p>
      <textarea id="addInput" rows="3" placeholder="输入股票名称或6位代码..."></textarea>
      <input id="addGroup" type="text" value="手动自选" placeholder="分组名称（默认：手动自选）">
      <div class="modal-actions">
        <button class="btn btn-gray" onclick="closeModal('addModal')">取消</button>
        <button class="btn btn-primary" id="btnDoAdd" onclick="submitAddStocks()">识别并加入</button>
      </div>
    </div>
  </div>

  <!-- 绑定遥控器弹窗 -->
  <div class="modal-bg" id="patModal">
    <div class="modal">
      <h3>⚙️ 绑定 GitHub 遥控钥匙（仅存本机）</h3>
      <p>粘贴你的 GitHub 个人钥匙（ghp_ 开头，已勾 repo 与 workflow）。钥匙只保存在你这部手机本地，不会上传到代码库。</p>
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
let STATE = __INITIAL_DATA_JSON__;
let AUTO_LIVE = true;
let LIVE_TIMER = null;
let LAST_LIVE_TIME = "等待刷新";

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
function getLwToken() { return (localStorage.getItem("DWL_LW_TOKEN") || "").trim(); }

function showStatus(msg, isErr) {
  const el = document.getElementById("statusBar");
  el.innerHTML = msg;
  el.className = "status-bar show" + (isErr ? " err" : "");
}
function openModal(id) { document.getElementById(id).classList.add("show"); }
function closeModal(id) { document.getElementById(id).classList.remove("show"); }

function updateButtonsState() {
  document.getElementById("btnBind").textContent = getPat() ? "🔑 遥控已绑定" : "⚙️ 绑定遥控器";
  document.getElementById("btnLwLogin").textContent = getLwToken() ? "✅ 老王Token已存" : "🔑 老王登录/Token";
}
function openPatModal() {
  document.getElementById("patInput").value = getPat();
  openModal("patModal");
}
function savePat() {
  const v = document.getElementById("patInput").value.trim();
  if (!v) return alert("请先粘贴 GitHub 钥匙");
  localStorage.setItem("DWL_GH_PAT", v);
  updateButtonsState();
  closeModal("patModal");
  showStatus("✅ 遥控钥匙已保存在本机！", false);
  syncLatestDataFromGh();
}
function clearPat() {
  localStorage.removeItem("DWL_GH_PAT");
  updateButtonsState();
  closeModal("patModal");
  showStatus("已清除本机保存的遥控钥匙。", false);
}
function requirePat() {
  if (!getPat()) { openPatModal(); return false; }
  return true;
}

function openLwModal() {
  document.getElementById("lwTokenInput").value = getLwToken();
  openModal("lwModal");
}
function clearLwToken() {
  localStorage.removeItem("DWL_LW_TOKEN");
  updateButtonsState();
  closeModal("lwModal");
  showStatus("已清除本机保存的老王 Token。", false);
}
async function saveLwTokenAndTest() {
  const tok = document.getElementById("lwTokenInput").value.trim();
  if (!tok) return alert("请先粘贴老王 32 位 token");
  localStorage.setItem("DWL_LW_TOKEN", tok);
  updateButtonsState();
  closeModal("lwModal");
  await tryLocalLwFetch(true);
}

// === 本机浏览器直连老王接口尝试（受老王服务器跨域/CORS策略影响，若被浏览器拦截会给出明确提示） ===
async function tryLocalLwFetch(showNotice) {
  const tok = getLwToken();
  const rows = STATE.rows || [];
  if (!tok || !rows.length) {
    if (showNotice) showStatus("请先在「🔑 老王登录/Token」里填入 token。", true);
    return false;
  }
  if (showNotice) showStatus("正在本机尝试直连老王量化接口拉取明暗盘...", false);
  let hit = 0;
  let blockedOrExpired = "";

  for (let i = 0; i < rows.length; i++) {
    const r = rows[i];
    try {
      const url = `https://api.ossec.cn/v1/stock/gray_money?token=${encodeURIComponent(tok)}&keyword=${encodeURIComponent(r.code)}&days=1`;
      const resp = await fetch(url, { mode: "cors" });
      const data = await resp.json();
      if (data && (data.code === 0 || data.code === "0" || data.plain_money !== undefined)) {
        const mp = Number(data.plain_money || 0) / 10000.0;
        const tot = Number(data.total_money || 0) / 10000.0;
        const ap = tot - mp;
        let g30 = null;
        if (Array.isArray(data.gray_money_line) && data.gray_money_line.length >= 2) {
          const lastPt = data.gray_money_line[data.gray_money_line.length - 1];
          const prevPt = data.gray_money_line[Math.max(0, data.gray_money_line.length - 31)];
          g30 = Number(lastPt.gray_money || 0) - Number(prevPt.gray_money || 0);
        }
        r.lw_mingpan = Number(mp.toFixed(2));
        r.lw_anpan = Number(ap.toFixed(2));
        r.lw_total = Number(tot.toFixed(2));
        r.gray_30m = g30 != null ? Number(g30.toFixed(1)) : null;
        hit++;
      } else {
        blockedOrExpired = data.msg || ("code=" + data.code);
        if (hit === 0) break;
      }
    } catch (e) {
      blockedOrExpired = "浏览器跨域拦截或网络受限(" + e.message + ")";
      if (hit === 0) break;
    }
    await new Promise(res => setTimeout(res, 250));
  }

  if (hit > 0) {
    STATE.fund_status = `本机直连命中 ${hit}/${rows.length} + 腾讯对照`;
    STATE.update_time = new Date().toTimeString().slice(0, 5);
    STATE.ossec_expired = false;
    renderTable();
    if (showNotice) showStatus(`✅ 本机直连成功！已填入 ${hit}/${rows.length} 只股票的老王明暗盘数据。`, false);
    return true;
  } else {
    if (showNotice) {
      showStatus(
        `⚠️ 本机直连未拿到老王数据（${esc(blockedOrExpired)}）。原因通常是老王接口限制了跨站网页直接读取，或 token 已失效。建议：1）重新登录老王更新 token；2）或点「🔄 刷新明暗盘」让云端跑最新行情+腾讯对照，同时对照老王页面查看。`,
        true
      );
    }
    return false;
  }
}

async function fetchAllFundsNow(showNotice) {
  const localOk = await tryLocalLwFetch(false);
  if (localOk) {
    if (showNotice) showStatus("✅ 已通过本机拉取最新老王明暗盘并刷新表格！", false);
    return;
  }
  if (!requirePat()) return;
  await triggerCloudWatch("watch_only", "正在后台刷新行情、双源资金与实战研判...");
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
function fmtPct(val) {
  if (val === null || val === undefined || isNaN(val)) return "";
  const n = Number(val);
  return `${n >= 0 ? "+" : ""}${n.toFixed(2)}%`;
}

function renderTable() {
  const expBanner = document.getElementById("expiredBanner");
  if (STATE.ossec_expired && !getLwToken()) {
    expBanner.innerHTML = `💡 <b>提示</b>：云端老王接口返回鉴权提示（${esc(STATE.ossec_err || "需登录")}）。你可点上方 <b>「🔑 老王登录/Token」</b> 填入本机 token 试拉，或直接对照老王页面使用。`;
    expBanner.className = "alert-expired show";
  } else {
    expBanner.className = "alert-expired";
  }

  const rows = STATE.rows || [];
  let resCnt = 0, hidCnt = 0, warnCnt = 0;
  const htmlList = rows.map(r => {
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

    const lwPlainCell = r.lw_mingpan != null
      ? `${fmtNum(r.lw_mingpan, 1)}<span class="sub">${fmtPct(r.lw_plain_mv_pct)}</span>`
      : `<span class="sub">-</span>`;

    let lwGraySub = "";
    if (r.gray_30m != null && !isNaN(r.gray_30m)) {
      const m = Number(r.gray_30m);
      const mCls = m > 0 ? "up" : (m < 0 ? "down" : "");
      lwGraySub = `<span class="sub">30分 <span class="${mCls}">${m >= 0 ? "+" : ""}${m.toFixed(0)}</span></span>`;
    }
    const lwGrayCell = r.lw_anpan != null ? `${fmtNum(r.lw_anpan, 1)}${lwGraySub}` : `<span class="sub">-</span>`;

    const lwTotCell = r.lw_total != null
      ? `${fmtNum(r.lw_total, 1)}<span class="sub">占流 ${fmtPct(r.lw_total_mv_pct)}</span>`
      : `<span class="sub">-</span>`;

    const txCell = (r.tx_main != null || r.tx_small != null)
      ? `主 ${fmtNum(r.tx_main, 1)}<span class="sub">小 ${fmtNum(r.tx_small, 1)}</span>`
      : `-`;

    const vwapTxt = r.vwap_tag ? `<span class="sub">${esc(r.vwap_tag)}</span>` : "";
    const sigTip = r.signal_tip ? `<span class="sub">${esc(r.signal_tip)}</span>` : "";

    return `<tr class="${rowCls}" data-code="${esc(r.code)}">
      <td><span class="name">${esc(r.name)}</span><span class="code">${esc(r.code)}</span></td>
      <td>${v98Cell}</td>
      <td>${Number(r.price || 0).toFixed(2)}</td>
      <td class="${chgCls}">${chg >= 0 ? "+" : ""}${chg.toFixed(2)}%</td>
      <td>${Number(r.hsl || 0).toFixed(1)}%${vwapTxt}</td>
      <td>${lwPlainCell}</td>
      <td>${lwGrayCell}</td>
      <td>${lwTotCell}</td>
      <td>${txCell}</td>
      <td>${r.d_active == null ? "-" : r.d_active}</td>
      <td><span class="badge">${esc(sig)}</span>${sigTip}</td>
      <td>${defRes}</td>
      <td><button class="btn-del" onclick="deleteStock('${esc(r.code)}','${esc(r.name)}')">删</button></td>
    </tr>`;
  });

  document.getElementById("tbody").innerHTML = htmlList.length ? htmlList.join("") : '<tr><td colspan="13">当前股票池为空，点击上方「🎯 跑V9.8选股」「➕ 加股」或「📷 截图识股」</td></tr>';
  document.getElementById("cntTotal").textContent = rows.length;
  document.getElementById("cntRes").textContent = resCnt;
  document.getElementById("cntHid").textContent = hidCnt;
  document.getElementById("cntWarn").textContent = warnCnt;
  document.getElementById("metaLine").textContent =
    `资金更新：${STATE.update_time || "--"}（${STATE.fund_status || ""}） ｜ 现价刷新：${LAST_LIVE_TIME}`;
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
  if (!resp.ok) throw new Error(data.message || ("HTTP " + resp.status));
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

async function syncLatestDataFromGh() {
  if (!getPat() || !REPO) return;
  try {
    const { data } = await ghGetJsonFile("docs/data.json");
    if (data && Array.isArray(data.rows)) {
      STATE = data;
      renderTable();
      refreshLiveQuotes(false);
      if (getLwToken()) await tryLocalLwFetch(false);
    }
  } catch (e) {
    console.log("同步data.json跳过:", e.message);
  }
}

async function triggerCloudWatch(runMode, tipMsg, extraInputs={}) {
  if (!requirePat()) return;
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
        } else {
          showStatus(`⚠️ 云端任务失败（状态：${run.conclusion}），请点 GitHub Actions 查看报错日志。`, true);
        }
        break;
      } else {
        showStatus(`⏳ ${tipMsg}（已用 ${sec} 秒，状态：${run.status}）`, false);
      }
    }
    if (!done) showStatus("⏳ 云端仍在运行，稍后可刷新网页查看结果。", false);
  } catch (e) {
    showStatus("❌ 遥控触发失败：" + e.message, true);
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
    const { sha, data: pool } = await ghGetJsonFile("stock_pool.json");
    const today = new Date(Date.now() + 8 * 3600000).toISOString().slice(0, 10);
    const exist = new Set(pool.map(x => String(x.code)));
    let addCnt = 0;

    for (const s of resolved) {
      if (!exist.has(s.code)) {
        pool.unshift({ code: s.code, name: s.name, group, source: "manual", added_date: today });
        exist.add(s.code); addCnt++;
      }
    }
    if (addCnt > 0) {
      await ghPutFile("stock_pool.json", utf8ToB64(JSON.stringify(pool, null, 2)), `网页新增股票 ${addCnt} 只`, sha);
      const failTip = failed.length ? `（未识别：${failed.join("、")}）` : "";
      await triggerCloudWatch("watch_only", `已加入 ${addCnt} 只新股${failTip}，正在后台刷新数据...`);
    } else {
      showStatus("所选股票已在监控池中，无需重复添加。", false);
    }
  } catch (e) {
    showStatus("❌ 新增股票失败：" + e.message, true);
  } finally {
    btn.disabled = false; btn.textContent = "识别并加入";
  }
}

async function deleteStock(code, name) {
  if (!requirePat()) return;
  if (!confirm(`确定将 ${name}(${code}) 移出关注清单吗？`)) return;
  showStatus(`正在移出 ${name}(${code})...`, false);
  try {
    const { sha, data: pool } = await ghGetJsonFile("stock_pool.json");
    const newPool = pool.filter(x => String(x.code) !== String(code));
    await ghPutFile("stock_pool.json", utf8ToB64(JSON.stringify(newPool, null, 2)), `网页删除股票 ${code}`, sha);
    STATE.rows = (STATE.rows || []).filter(r => String(r.code) !== String(code));
    renderTable();
    try {
      const { sha: dSha } = await ghGetJsonFile("docs/data.json");
      await ghPutFile("docs/data.json", utf8ToB64(JSON.stringify(STATE, null, 2)), `同步移除 ${code}`, dSha);
    } catch (_) {}
    showStatus(`✅ 已移出 ${name}(${code})。`, false);
  } catch (e) {
    showStatus("❌ 删除失败：" + e.message, true);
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

updateButtonsState();
renderTable();
refreshLiveQuotes(false);
startLiveLoop();
syncLatestDataFromGh();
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


def fetch_ossec_fund(code: str):
    if not OSSEC_TOKEN:
        return None, False, "未配置OSSEC_TOKEN"

    url = "https://api.ossec.cn/v1/stock/gray_money"
    params = {"token": OSSEC_TOKEN, "keyword": code, "days": 1}
    headers = {
        "Origin": "https://stock.ossec.cn",
        "Referer": "https://stock.ossec.cn/tools",
        "Accept": "application/json, text/plain, */*",
    }
    if OSSEC_COOKIE:
        headers["Cookie"] = OSSEC_COOKIE

    try:
        resp = SESSION.get(url, params=params, headers=headers, timeout=8)
    except Exception as e:
        return None, False, f"网络超时:{e}"

    if resp.status_code in (401, 403):
        return None, True, f"HTTP {resp.status_code} 鉴权拒绝"

    try:
        data = resp.json()
    except Exception:
        return None, False, f"非JSON响应(HTTP {resp.status_code})"

    ret_code = data.get("code")
    is_vip = data.get("is_vip")
    msg = str(data.get("msg") or data.get("message") or "")

    if ret_code not in (0, "0", None):
        expired = any(k in msg.lower() for k in ("login", "token", "auth", "vip", "登录", "过期", "失效", "权限")) or ret_code in (401, 403, -1)
        return None, expired, f"code={ret_code} {msg}"
    if is_vip == 0:
        return None, True, "接口返回 is_vip=0（登录态失效）"

    gray_30m = None
    plain_30m = None
    gray_drawdown = 0.0
    line = data.get("gray_money_line")
    if isinstance(line, list) and len(line) >= 2:
        last_pt = line[-1]
        prev_pt = line[max(0, len(line) - 31)]
        gray_30m = round(safe_float(last_pt.get("gray_money")) - safe_float(prev_pt.get("gray_money")), 2)
        plain_30m = round(safe_float(last_pt.get("plain_money")) - safe_float(prev_pt.get("plain_money")), 2)
        peaks = [safe_float(pt.get("gray_money")) for pt in line]
        peak_gray = max(peaks) if peaks else 0.0
        if peak_gray > 0:
            gray_drawdown = round(max(0.0, peak_gray - safe_float(last_pt.get("gray_money"))), 2)

    plain_raw = data.get("plain_money")
    total_raw = data.get("total_money")
    if plain_raw is not None and total_raw is not None:
        mp = safe_float(plain_raw) / 10000.0
        tot = safe_float(total_raw) / 10000.0
        return {
            "mingpan": round(mp, 2),
            "anpan": round(tot - mp, 2),
            "total": round(tot, 2),
            "gray_30m": gray_30m,
            "plain_30m": plain_30m,
            "gray_drawdown": gray_drawdown,
            "source": "老王L2",
        }, False, "OK"

    if isinstance(line, list) and line:
        last = line[-1]
        mp = safe_float(last.get("plain_money"))
        ap = safe_float(last.get("gray_money"))
        return {
            "mingpan": round(mp, 2),
            "anpan": round(ap, 2),
            "total": round(mp + ap, 2),
            "gray_30m": gray_30m,
            "plain_30m": plain_30m,
            "gray_drawdown": gray_drawdown,
            "source": "老王分时",
        }, False, "OK(分时)"

    return None, False, "返回数据缺少明暗盘字段"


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
        "gray_30m": None,
        "plain_30m": None,
        "gray_drawdown": 0.0,
        "source": "腾讯估算",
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


def detect_pro_signal(primary_fund, d_active, rt, is_l2: bool):
    if not primary_fund:
        return "⚪数据缺失", "", {"plain_mv_pct": None, "total_mv_pct": None, "vwap_tag": ""}

    mp = primary_fund["mingpan"]
    ap = primary_fund["anpan"]
    tot = primary_fund["total"]
    g30 = primary_fund.get("gray_30m")
    g_dd = primary_fund.get("gray_drawdown", 0.0)
    d = d_active if d_active is not None else 0.0

    mv_wan = max(rt["float_mv_wan"], 1.0)
    amt_wan = max(rt["turnover_wan"], 1.0)
    plain_mv_pct = round(mp / mv_wan * 100.0, 2)
    gray_mv_pct = round(ap / mv_wan * 100.0, 2)
    total_mv_pct = round(tot / mv_wan * 100.0, 2)
    total_amt_pct = round(tot / amt_wan * 100.0, 1)
    g30_mv_pct = (g30 / mv_wan * 100.0) if g30 is not None else 0.0
    dd_mv_pct = g_dd / mv_wan * 100.0

    price, high, low, open_p, vwap = rt["price"], rt["high"], rt["low"], rt["open"], rt["vwap"]
    chg = rt["change_pct"]
    above_vwap = (vwap <= 0) or (price >= vwap * 0.997)
    pullback_pct = ((high - price) / high * 100.0) if high > 0 else 0.0
    amp = max(high - low, 0.001)
    upper_shd = (high - max(open_p, price)) / amp

    if pullback_pct >= 2.5:
        vwap_tag = f"回落{pullback_pct:.1f}%"
    elif above_vwap:
        vwap_tag = "均线上"
    else:
        vwap_tag = "均线下"

    metrics = {
        "plain_mv_pct": plain_mv_pct,
        "total_mv_pct": total_mv_pct,
        "vwap_tag": vwap_tag,
    }
    src_sfx = "" if is_l2 else "·腾讯参考"

    if (mp > 0 and ap < 0 and (gray_mv_pct <= -0.15 or tot < 0 or g30_mv_pct <= -0.10)) or (
        chg >= 2.5 and mp > 0 and gray_mv_pct <= -0.22
    ):
        return "⚠️明拉暗砸", f"表面大单拉·暗中派发{src_sfx}", metrics

    if (pullback_pct >= 2.5 or upper_shd >= 0.42) and (
        (g30 is not None and g30_mv_pct <= -0.08) or dd_mv_pct >= 0.18 or tot < 0
    ):
        return "📉冲高抛压", f"借高兑现·上方压盘重{src_sfx}", metrics

    if mp > 0 and ap > 0 and (total_mv_pct >= 0.30 or total_amt_pct >= 8.0) and above_vwap and d >= 7.5:
        tip = "尾盘加速抢筹" if (g30 is not None and g30_mv_pct >= 0.08) else f"净入占额{total_amt_pct:+.0f}%"
        return "🔥明暗强共振", f"{tip}{src_sfx}", metrics

    if ap > 0 and tot > 0 and gray_mv_pct >= 0.25 and above_vwap and (
        (g30 is not None and (g30_mv_pct >= 0.10 or (g30 > 0 and g30 >= ap * 0.35)))
        or gray_mv_pct >= 0.45
    ):
        return "🚀暗盘涌动", f"拆单持续扫货·势能强{src_sfx}", metrics

    if mp <= 0 and ap > 0 and (gray_mv_pct >= 0.18 or tot > 0) and chg >= -3.5:
        tip = "承接有力·疑似洗盘" if above_vwap else "低位暗接·等翻红"
        return "🟡明砸暗吸", f"{tip}{src_sfx}", metrics

    if mp < 0 and ap < 0 and (total_mv_pct <= -0.25 or ((not above_vwap) and total_amt_pct <= -6.0)):
        return "❌资金溃散", f"明暗双逃·果断规避{src_sfx}", metrics

    if tot > 0 and ap > 0:
        return "🔍温和净入", f"占流{total_mv_pct:+.2f}%{src_sfx}", metrics
    if tot < 0 and ap < 0:
        return "🔍温和净出", f"占流{total_mv_pct:+.2f}%{src_sfx}", metrics
    return "🔍分歧博弈", f"占流{total_mv_pct:+.2f}%{src_sfx}", metrics


def signal_rank(sig: str) -> int:
    if "强共振" in sig:
        return 7
    if "涌动" in sig:
        return 6
    if "暗吸" in sig:
        return 5
    if "净入" in sig:
        return 4
    if "博弈" in sig:
        return 3
    if "净出" in sig:
        return 2
    if "抛压" in sig or "明拉" in sig:
        return 1
    return 0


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
    print(f"✅ 已输出双源看板 {HTML_OUT} 与数据 {DATA_OUT}", flush=True)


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

    pool = load_pool()
    if not pool:
        render_outputs({
            "update_time": now_str, "trade_date": trade_date,
            "fund_status": "空池", "ossec_expired": False, "ossec_err": "", "rows": [],
        })
        return

    symbols = [f"{get_market_prefix(item['code'])}{item['code']}" for item in pool]
    print(f"开始拉取 {len(symbols)} 只股票行情、老王L2明暗盘与腾讯资金...", flush=True)
    qt_map = fetch_qt_batch(symbols)
    ff_map = fetch_ff_batch(symbols)
    pk_map = fetch_pk_batch(symbols)

    kline_map = {}
    with ThreadPoolExecutor(max_workers=8) as ex:
        for sym, df in zip(symbols, ex.map(fetch_kline_qq, symbols)):
            kline_map[sym] = df

    ossec_expired = False
    ossec_err_reason = ""
    ossec_ok_cnt = 0
    rows = []

    for idx, item in enumerate(pool):
        code = item["code"]
        sym = f"{get_market_prefix(code)}{code}"
        rt = qt_map.get(sym)
        if not rt or rt["price"] <= 0:
            continue

        d_val = calc_d_active(kline_map.get(sym), rt)
        tx_fund = calc_tx_fund(rt, ff_map.get(sym), pk_map.get(sym))
        lw_fund = None

        if OSSEC_TOKEN and not ossec_expired:
            lw_fund, expired, reason = fetch_ossec_fund(code)
            if lw_fund:
                ossec_ok_cnt += 1
                if idx == 0:
                    print(f"[老王L2首条命中] {code}: 明={lw_fund['mingpan']}万 暗={lw_fund['anpan']}万 30分={lw_fund['gray_30m']}万", flush=True)
            else:
                print(f"[老王L2未命中] {code}: {reason}", flush=True)
                if expired:
                    ossec_expired = True
                    ossec_err_reason = reason
            time.sleep(1.0)

        primary = lw_fund if lw_fund else tx_fund
        sig, sig_tip, metrics = detect_pro_signal(primary, d_val, rt, is_l2=bool(lw_fund))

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
            "lw_mingpan": lw_fund["mingpan"] if lw_fund else None,
            "lw_anpan": lw_fund["anpan"] if lw_fund else None,
            "lw_total": lw_fund["total"] if lw_fund else None,
            "gray_30m": lw_fund.get("gray_30m") if lw_fund else None,
            "lw_plain_mv_pct": metrics["plain_mv_pct"] if lw_fund else None,
            "lw_total_mv_pct": metrics["total_mv_pct"] if lw_fund else None,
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

    if ossec_ok_cnt > 0:
        fund_status = f"老王L2命中 {ossec_ok_cnt}/{len(rows)} + 腾讯对照"
    elif ossec_expired:
        fund_status = "老王需登录(暂看腾讯)"
    elif not OSSEC_TOKEN:
        fund_status = "未配Token(仅腾讯)"
    else:
        fund_status = "老王未命中(仅腾讯)"

    render_outputs({
        "update_time": now_str,
        "trade_date": trade_date,
        "fund_status": fund_status,
        "ossec_expired": ossec_expired,
        "ossec_err": ossec_err_reason,
        "rows": rows,
    })

    key_alerts = [r for r in rows if any(k in r["signal"] for k in ["🔥", "🚀", "🟡", "⚠️", "📉"])]
    lines = [
        f"### 📋 D-WatchList 双源实战盯盘",
        f"> 时间：{now_str} | 监控 {len(rows)} 只 | 状态：**{fund_status}**",
    ]

    if ocr_info:
        add_s = "、".join(ocr_info.get("added", [])) or "无新增（均已在池中或未认出有效A股）"
        lines.append(f"📷 **截图识股结果**：新入池 {add_s}")

    show_list = key_alerts[:10] if key_alerts else rows[:10]
    lines.append("#### 🔔 实战资金异动" if key_alerts else "#### 🔍 监控池双源体检（前 10 只）")

    for r in show_list:
        tag_s = f" [{r['v98_tag']}]" if r["v98_tag"] else ""
        if r["lw_mingpan"] is not None:
            m30 = f" (30分{r['gray_30m']:+.0f}万)" if r["gray_30m"] is not None else ""
            lw_s = f"老王L2：明 `{r['lw_mingpan']:+.1f}万` / 暗 `{r['lw_anpan']:+.1f}万`{m30}"
        else:
            lw_s = "老王L2：`-`"
        tx_s = f"腾讯：主 `{r['tx_main']:+.1f}万` / 小 `{r['tx_small']:+.1f}万`" if r["tx_main"] is not None else "腾讯：`-`"
        lines.append(
            f"- **{r['name']}({r['code']})**{tag_s} **{r['signal']}**（{r['signal_tip']}）  \n"
            f"  现价 `{r['price']}`({r['change_pct']:+.2f}%·{r['vwap_tag']}) | D值 `{r['d_active']}`  \n"
            f"  {lw_s}  \n"
            f"  {tx_s}"
        )

    pages_url = get_pages_url()
    if pages_url:
        lines.append(f"🌐 **[点此打开手机实时双源看板]({pages_url})**")

    send_dingtalk("D-WatchList 双源实战盯盘", "\n\n".join(lines))


if __name__ == "__main__":
    main()