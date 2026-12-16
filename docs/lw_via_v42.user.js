// ==UserScript==
// @name         老王全池极速回传助手 V4.2（Via浏览器专版 · 行情中枢全保留 + sessionid/token双锁防掉登）
// @namespace    https://viayoo.com/
// @version      4.2
// @description  专为 Via 浏览器定制（@grant none 100%兼容）：完整保留 V3.6 老王行情中枢（宏观/主线板块/热榜新粉/涨停情绪梯队/美股强映射）+ 新增 sessionid 30天长效Cookie自动续期 + 驾驶舱 URL 双向托管凭证（哪怕Via清缓存也免重登）+ 2并发稳态防403误踢
// @author       D-WatchList
// @run-at       document-start
// @match        *://*.ossec.cn/*
// @grant        none
// ==/UserScript==

(function () {
  "use strict";
  if (!location.hostname.includes("ossec.cn")) return;
  if (window.__LW_VIAYOO_V42__) return;
  window.__LW_VIAYOO_V42__ = true;

  const DEFAULT_BACK = "https://zgdlg123-hub.github.io/D-WatchList/";
  const CONCURRENCY = 2; // 降为2并发+微间隔，防止6并发触发老王403风控误清登录
  const HUB_KEY = "LW_HUB_V3";
  const URL_KEY = "LW_HUB_URLS_V3";
  const TOKEN_KEY = "LW_SAVED_TOKEN";
  const SID_KEY = "LW_SAVED_SESSIONID";
  const US_KEYS = ["AI算力", "半导体", "石油", "黄金", "军工", "游戏"];
  let isRunning = false;
  let autoTriggered = false;

  // ==================== 零、Via 浏览器防掉登核心：sessionid + token 双保险 & 30天长效 Cookie 回写 ====================
  function writePersistentSidCookie(sid) {
    const s = String(sid || "").trim();
    if (!s || s.length < 16) return;
    try {
      const exp = new Date(Date.now() + 30 * 86400 * 1000).toUTCString();
      document.cookie = `sessionid=${s}; path=/; domain=.ossec.cn; expires=${exp}; SameSite=Lax`;
      document.cookie = `sessionid=${s}; path=/; expires=${exp}; SameSite=Lax`;
    } catch (_) {}
  }

  function syncAndRestoreSessionCookie() {
    try {
      // 1) 先看驾驶舱跳过来时 URL 有没有携带托管的 dwl_sid / dwl_tok
      const hRaw = (location.hash || "").replace(/^#/, "");
      const qRaw = (location.search || "").replace(/^\?/, "");
      const pH = new URLSearchParams(hRaw);
      const pQ = new URLSearchParams(qRaw);
      const urlSid = (pH.get("dwl_sid") || pQ.get("dwl_sid") || "").trim();
      const urlTok = (pH.get("dwl_tok") || pQ.get("dwl_tok") || "").trim();
      if (urlSid && urlSid.length >= 16) {
        try { localStorage.setItem(SID_KEY, urlSid); } catch (_) {}
      }
      if (urlTok && urlTok.length >= 16) {
        try { localStorage.setItem(TOKEN_KEY, urlTok); } catch (_) {}
      }

      // 2) 检查当前页面 Cookie 里有没有刚扫完码的 sessionid（老王默认给的是无过期时间的临时会话Cookie，Via杀后台必丢！）
      const ck = String(document.cookie || "");
      const m = ck.match(/(?:^|;\s*)sessionid=([a-zA-Z0-9_.-]{16,128})/i);
      if (m && m[1]) {
        const curSid = m[1].trim();
        let prevSaved = "";
        try { prevSaved = String(localStorage.getItem(SID_KEY) || ""); } catch (_) {}
        try { localStorage.setItem(SID_KEY, curSid); } catch (_) {}
        // 立刻把老王的“临时会话 Cookie”原地升级重写为“30天持久化长效 Cookie”！
        if (prevSaved !== curSid || !window.__LW_SID_PROMOTED__) {
          window.__LW_SID_PROMOTED__ = true;
          writePersistentSidCookie(curSid);
        }
        return curSid;
      }

      // 3) 若浏览器刚重启把临时 Cookie 丢了，立刻从 localStorage 或 URL 托管参数里在 document-start 阶段0毫秒种回去！
      let savedSid = "";
      try { savedSid = String(localStorage.getItem(SID_KEY) || "").trim(); } catch (_) {}
      if (!savedSid && urlSid) savedSid = urlSid;
      if (savedSid && savedSid.length >= 16) {
        writePersistentSidCookie(savedSid);
        return savedSid;
      }
    } catch (_) {}
    return "";
  }

  // 在网页脚本还没跑之前（document-start）第一时间把 sessionid 种回 Cookie，直接点亮皇冠头像免弹二维码！
  syncAndRestoreSessionCookie();

  function saveTokenEverywhere(tok) {
    const t = String(tok || "").trim();
    if (!t || t.length < 16) return;
    try { localStorage.setItem(TOKEN_KEY, t); } catch (_) {}
  }

  function clearAuthEverywhere() {
    try {
      localStorage.removeItem(TOKEN_KEY);
      localStorage.removeItem(SID_KEY);
    } catch (_) {}
  }

  // ==================== 一、完整保留 V3.6 老王行情中枢（宏观/板块/热榜新粉/涨停梯队/美股映射） ====================
  function bjNow() {
    const b = new Date(Date.now() + 8 * 3600000);
    const p = n => String(n).padStart(2, "0");
    const d = `${b.getUTCFullYear()}-${p(b.getUTCMonth() + 1)}-${p(b.getUTCDate())}`;
    return { d, full: `${d} ${p(b.getUTCHours())}:${p(b.getUTCMinutes())}:${p(b.getUTCSeconds())}`, ms: Date.now() };
  }
  function loadHub() {
    const d = bjNow().d;
    try {
      const o = JSON.parse(localStorage.getItem(HUB_KEY) || "null");
      if (o && o.d === d) {
        if (o.m && o.m.up != null && o.m.dn != null) {
          const tot = o.m.up + (o.m.flat || 0) + o.m.dn;
          if (tot < 1000 || tot > 8000) {
            delete o.m.up;
            delete o.m.flat;
            delete o.m.dn;
          }
        }
        if (o.z && ((o.z.zt != null && (o.z.zt < 0 || o.z.zt > 500)) || (o.z.zb != null && (o.z.zb < 0 || o.z.zb > 500)) || (o.z.max != null && (o.z.max < 1 || o.z.max > 30)))) {
          o.z = null;
        }
        if (!("z" in o)) o.z = null;
        if (!("us" in o) || !Array.isArray(o.us)) o.us = [];
        return o;
      }
    } catch (_) {}
    return { d, ts: "", ms: 0, m: null, z: null, us: [], top: [], bot: [], hot: [] };
  }
  function saveHub(h) {
    try { const n = bjNow(); h.d = n.d; h.ts = n.full; h.ms = n.ms; localStorage.setItem(HUB_KEY, JSON.stringify(h)); } catch (_) {}
  }
  function saveUrl(k, u) {
    try {
      const s = String(u || "").trim();
      if (!s || s.includes("gray_money")) return;
      const abs = s.startsWith("/") ? (location.origin + s) : s;
      if (!/^https?:\/\//i.test(abs)) return;
      const mp = JSON.parse(localStorage.getItem(URL_KEY) || "{}");
      mp[k] = abs;
      localStorage.setItem(URL_KEY, JSON.stringify(mp));
    } catch (_) {}
  }
  function pickVal(obj, keys) {
    if (!obj || typeof obj !== "object") return undefined;
    for (let i = 0; i < keys.length; i++) {
      const v = obj[keys[i]];
      if (v !== undefined && v !== null && v !== "") return v;
    }
    return undefined;
  }
  function r2(v) {
    return (v == null || v === "" || !isFinite(Number(v))) ? null : Math.round(Number(v) * 100) / 100;
  }
  function r1(v) {
    return (v == null || v === "" || !isFinite(Number(v))) ? null : Math.round(Number(v) * 10) / 10;
  }
  function toNum(v) {
    if (v == null || v === "") return null;
    if (typeof v === "number") return isFinite(v) ? v : null;
    const m = String(v).trim().replace(/[,\x25+]/g, "").match(/^-?\d+(?:\.\d+)?/);
    return m ? parseFloat(m[0]) : null;
  }
  function toPctVal(v) {
    const n = toNum(v);
    if (n == null) return null;
    const norm = (n > 0 && n <= 1 && !String(v).includes("\x25")) ? (n * 100) : n;
    return (norm >= 0 && norm <= 100) ? r1(norm) : null;
  }
  function toYi(v) {
    if (v == null || v === "") return null;
    if (typeof v === "string") {
      const s = v.trim().replace(/,/g, "");
      const m = s.match(/[-+]?\d+(?:\.\d+)?/);
      if (!m) return null;
      const n = parseFloat(m[0]);
      if (s.includes("万亿")) return r2(n * 10000);
      if (s.includes("亿")) return r2(n);
      if (s.includes("万")) return r2(n / 10000);
      return Math.abs(n) > 1e6 ? r2(n / 1e8) : (Math.abs(n) > 5e4 ? r2(n / 1e4) : r2(n));
    }
    const n = Number(v);
    return !isFinite(n) ? null : (Math.abs(n) >= 1e6 ? r2(n / 1e8) : (Math.abs(n) >= 5e4 ? r2(n / 1e4) : r2(n)));
  }
  function cnBoardToNum(s) {
    const t = String(s || "").trim();
    if (/^\d+$/.test(t)) return parseInt(t, 10);
    const mp = { "首": 1, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5 };
    return mp[t] || 0;
  }
  function mergeZ(hub, patch) {
    if (!patch || typeof patch !== "object") return false;
    const cur = Object.assign({}, hub.z || {});
    let ok = false;
    if (patch.zt != null && patch.zt >= 0 && patch.zt <= 500) { cur.zt = Math.round(patch.zt); ok = true; }
    if (patch.zb != null && patch.zb >= 0 && patch.zb <= 500) { cur.zb = Math.round(patch.zb); ok = true; }
    if (patch.max != null && patch.max >= 1 && patch.max <= 30) { cur.max = Math.round(patch.max); ok = true; }
    if (patch.rate != null && patch.rate >= 0 && patch.rate <= 100) { cur.rate = r1(patch.rate); ok = true; }
    if (patch.r1 != null && patch.r1 >= 0 && patch.r1 <= 100) { cur.r1 = r1(patch.r1); ok = true; }
    if (patch.lb && typeof patch.lb === "object" && Object.keys(patch.lb).length) {
      cur.lb = Object.assign({}, cur.lb || {}, patch.lb);
      ok = true;
    }
    if (cur.zt != null && cur.zb != null && (cur.zt + cur.zb) > 0 && cur.rate == null) {
      cur.rate = r1(cur.zb / (cur.zt + cur.zb) * 100);
    }
    if (cur.lb && Array.isArray(cur.lb["1"]) && cur.lb["1"][1] > 0 && cur.r1 == null) {
      cur.r1 = r1(cur.lb["1"][0] / cur.lb["1"][1] * 100);
    }
    if (ok) hub.z = cur;
    return ok;
  }

  function inspectJson(url, root) {
    try {
      if (!root || typeof root !== "object") return;
      const u = String(url || "");
      if (u.includes("gray_money") || u.includes("github.com") || u.includes("gtimg.cn")) return;
      const hub = loadHub();
      const arrays = [];
      const seen = new Set();
      let changed = false;
      const isRankUrl = /rank|zt|limit|board|emotion|mood|ladder|time/i.test(u);

      (function walk(node, dep) {
        if (!node || typeof node !== "object" || dep > 4 || seen.has(node)) return;
        seen.add(node);
        // 顺手嗅探任何响应包里的 token 字段
        const maybeTok = pickVal(node, ["token", "access_token", "user_token"]);
        if (typeof maybeTok === "string" && /^[a-zA-Z0-9_.-]{16,128}$/.test(maybeTok.trim())) {
          saveTokenEverywhere(maybeTok.trim());
        }
        if (Array.isArray(node)) { if (node.length >= 2 && node[0] && typeof node[0] === "object") arrays.push(node); return; }

        const up = toNum(pickVal(node, ["up", "up_count", "rise_count", "rise"]));
        const dn = toNum(pickVal(node, ["down", "down_count", "fall_count", "fall"]));
        const flat = toNum(pickVal(node, ["flat", "flat_count", "unchanged"]));
        const med = toNum(pickVal(node, ["median", "median_pct", "mid_pct"]));
        const mf = toYi(pickVal(node, ["main_inflow", "main_net_inflow", "net_inflow", "zhuli_net"]));
        const mfd = toYi(pickVal(node, ["main_inflow_diff", "main_diff", "net_inflow_diff"]));
        const amt = toYi(pickVal(node, ["turnover", "amount", "total_amount", "market_amount"]));
        const amtd = toYi(pickVal(node, ["turnover_diff", "amount_diff", "total_amount_diff"]));
        const udTot = (up != null && dn != null) ? (up + (flat != null ? flat : 0) + dn) : 0;
        const udOk = udTot >= 1000 && udTot <= 8000;
        const sc = (udOk ? 2 : 0) + (mf != null ? 2 : 0) + ((amt != null && amt >= 1000) ? 2 : 0);
        if (sc >= 3) {
          const cur = Object.assign({}, hub.m || {});
          if (udOk) {
            cur.up = Math.round(up);
            cur.flat = flat != null ? Math.round(flat) : 0;
            cur.dn = Math.round(dn);
          }
          if (med != null && Math.abs(med) < 12) cur.med = r2(med);
          if (mf != null) cur.mf = r2(mf);
          if (mfd != null) cur.mfd = r2(mfd);
          if (amt != null) cur.amt = r2(amt);
          if (amtd != null) cur.amtd = r2(amtd);
          hub.m = cur; saveUrl("m", u); changed = true;
        }

        const ztN = toNum(pickVal(node, ["zt_count", "limit_up_count", "zt_num", "up_limit_count", "seal_count", "fengban_count", "limit_up"]));
        const zbN = toNum(pickVal(node, ["zb_count", "zhaban_count", "broken_count", "bomb_count", "open_limit_count", "explode_count", "zhaban"]));
        const zbR = toPctVal(pickVal(node, ["zb_rate", "zhaban_rate", "broken_rate", "bomb_rate", "open_rate", "explode_rate"]));
        const fbR = toPctVal(pickVal(node, ["fb_rate", "fengban_rate", "seal_rate", "limit_up_rate"]));
        const maxB = toNum(pickVal(node, ["max_board", "max_lianban", "max_lb", "highest_board", "max_height", "top_board", "lb_max"]));
        const r1V = toPctVal(pickVal(node, ["first_seal_rate", "first_board_rate", "one_board_rate", "r1_rate", "board1_rate"]));
        const zHits = (ztN != null ? 1 : 0) + (zbN != null ? 1 : 0) + (zbR != null || fbR != null ? 1 : 0) + (maxB != null ? 1 : 0) + (r1V != null ? 1 : 0);
        if (zHits >= 2) {
          const zPatch = {};
          if (ztN != null && ztN >= 0 && ztN <= 500) zPatch.zt = ztN;
          if (zbN != null && zbN >= 0 && zbN <= 500) zPatch.zb = zbN;
          if (zbR != null) zPatch.rate = zbR;
          else if (fbR != null) zPatch.rate = r1(100 - fbR);
          if (maxB != null && maxB >= 1 && maxB <= 30) zPatch.max = maxB;
          if (r1V != null) zPatch.r1 = r1V;
          if (mergeZ(hub, zPatch)) { saveUrl("z", u); changed = true; }
        }

        Object.values(node).forEach(v => { if (v && typeof v === "object") walk(v, dep + 1); });
      })(root, 0);

      for (let a = 0; a < arrays.length; a++) {
        const arr = arrays[a];

        if (arr.length >= 2 && arr.length <= 15) {
          const lbMap = {};
          let lbHits = 0, sumZt = 0, sumZb = 0, maxLvl = 0;
          for (let i = 0; i < arr.length; i++) {
            const it = arr[i];
            if (!it || typeof it !== "object") continue;
            const lvRaw = pickVal(it, ["board", "boards", "level", "lb", "lianban", "board_num", "step"]);
            const lv = cnBoardToNum(String(lvRaw || "").replace(/连?板/g, ""));
            if (lv < 1 || lv > 25) continue;
            const okN = toNum(pickVal(it, ["sealed", "zt", "zt_count", "success", "count", "num", "fengban"]));
            const badN = toNum(pickVal(it, ["broken", "zb", "zb_count", "fail", "zhaban"]));
            const totN = toNum(pickVal(it, ["total", "ever", "ever_zt", "try_count", "all_count"]));
            if (okN == null) continue;
            const effTot = totN != null ? totN : (badN != null ? (okN + badN) : null);
            if (effTot == null || effTot < okN || effTot > 500) continue;
            lbHits++;
            sumZt += okN;
            sumZb += (effTot - okN);
            if (okN > 0 && lv > maxLvl) maxLvl = lv;
            if (lv <= 5) lbMap[String(lv)] = [Math.round(okN), Math.round(effTot)];
          }
          if (lbHits >= 2) {
            const zp = { zt: sumZt, zb: sumZb, lb: lbMap };
            if (maxLvl >= 1) zp.max = maxLvl;
            if (mergeZ(hub, zp)) { saveUrl("z", u); changed = true; }
            continue;
          }
        }

        if (arr.length >= 5) {
          let ztListHits = 0, ztCnt = 0, zbCnt = 0, maxH = 0;
          const lbStat = {};
          for (let i = 0; i < arr.length; i++) {
            const it = arr[i];
            if (!it || typeof it !== "object") continue;
            const cm = String(pickVal(it, ["code", "stock_code", "symbol", "sc"]) || "").match(/((?:60|00|30|68)\d{4})/);
            if (!cm) continue;
            const bRaw = pickVal(it, ["lianban", "board_num", "boards", "continue_days", "continue_board", "zt_days", "lb_count", "limit_days", "days", "lb"]);
            const ztTime = pickVal(it, ["first_zt_time", "last_zt_time", "zt_time", "limit_up_time", "seal_time"]);
            const brkRaw = pickVal(it, ["is_broken", "zhaban", "is_zhaban", "broken", "is_open", "status", "zt_status", "open_times"]);
            if (bRaw === undefined && ztTime === undefined && brkRaw === undefined) continue;
            if (!isRankUrl && bRaw === undefined && ztTime === undefined) continue;
            ztListHits++;
            let isBrk = false;
            if (typeof brkRaw === "boolean") isBrk = brkRaw;
            else if (typeof brkRaw === "string") isBrk = /炸|破|开板|broken|open|fail/i.test(brkRaw);
            else if (typeof brkRaw === "number" && (it.is_broken != null || it.is_zhaban != null || it.broken != null)) isBrk = brkRaw === 1;
            const lvNum = Math.max(1, Math.min(25, Math.round(toNum(String(bRaw || "1").replace(/连?板|天/g, "")) || 1)));
            if (isBrk) zbCnt++;
            else { ztCnt++; if (lvNum > maxH) maxH = lvNum; }
            if (lvNum <= 5) {
              const k = String(lvNum);
              if (!lbStat[k]) lbStat[k] = [0, 0];
              if (!isBrk) lbStat[k][0]++;
              lbStat[k][1]++;
            }
          }
          if (ztListHits >= 5) {
            const zp = { zt: ztCnt, zb: zbCnt };
            if (maxH >= 1) zp.max = maxH;
            if (Object.keys(lbStat).length) zp.lb = lbStat;
            if (mergeZ(hub, zp)) { saveUrl("z", u); changed = true; }
            continue;
          }
        }

        if (arr.length < 6) continue;
        const secs = [];
        let isStk = false;
        for (let i = 0; i < arr.length; i++) {
          const it = arr[i];
          if (!it || typeof it !== "object") continue;
          const rc = String(pickVal(it, ["code", "stock_code", "symbol"]) || "").trim();
          if (/^(?:sh|sz)?(60|00|30|68)\d{4}$/i.test(rc)) { isStk = true; break; }
          const nm = String(pickVal(it, ["name", "sector_name", "bk_name", "board_name", "industry_name"]) || "").trim();
          const fl = toYi(pickVal(it, ["net_inflow", "main_inflow", "net", "inflow", "flow", "f62"]));
          if (!nm || nm.length < 2 || nm.length > 14 || fl == null) continue;
          const zt = toNum(pickVal(it, ["zt_count", "zt", "limit_up", "limit_up_count"]));
          const pct = r2(toNum(pickVal(it, ["pct", "change_pct", "chg", "f3"])));
          secs.push({ n: nm.replace(/[ⅠⅡ]+$/g, ""), p: pct, f: fl, zt: zt != null ? Math.round(zt) : 0 });
        }
        if (!isStk && secs.length >= 8) {
          const uniq = {};
          secs.forEach(x => { if (!uniq[x.n] || Math.abs(x.f) > Math.abs(uniq[x.n].f)) uniq[x.n] = x; });
          const s = Object.values(uniq).sort((x, y) => y.f - x.f);
          const top = s.filter(x => x.f > 0).slice(0, 8);
          const bot = s.filter(x => x.f < 0).slice(-5).reverse();
          if (top.length) hub.top = top;
          if (bot.length) hub.bot = bot;
          if (top.length || bot.length) { saveUrl("s", u); changed = true; }
          continue;
        }
        const hots = [];
        for (let i = 0; i < arr.length; i++) {
          const it = arr[i];
          if (!it || typeof it !== "object") continue;
          const cm = String(pickVal(it, ["code", "stock_code", "symbol", "sc"]) || "").match(/((?:60|00|30|68)\d{4})/);
          if (!cm) continue;
          const nfRaw = pickVal(it, ["new_fan", "new_fans", "new_fan_ratio", "new_fan_pct", "newFanRatio", "new_rate"]);
          if (nfRaw === undefined && it.rank === undefined && it.rank_change === undefined && it.hot_rank === undefined) continue;
          let nf = toNum(nfRaw);
          nf = (nf != null && nf > 0 && nf <= 1) ? r2(nf * 100) : r2(nf);
          const rk = Math.round(toNum(pickVal(it, ["rank", "rk", "hot_rank"])) || (i + 1));
          const nm = String(pickVal(it, ["name", "stock_name", "sn"]) || "").trim();
          const pct = r2(toNum(pickVal(it, ["pct", "change_pct", "chg", "f3"])));
          const rc = String(pickVal(it, ["rank_change", "rank_diff", "rc"]) || "").trim();
          hots.push({ rk, c: cm[1], n: nm, p: pct, nf, rc });
        }
        if (hots.length >= 8) {
          hots.sort((x, y) => x.rk - y.rk);
          hub.hot = hots.slice(0, 20);
          saveUrl("h", u);
          changed = true;
        }
      }
      if (changed) { saveHub(hub); updateBadge(); }
    } catch (_) {}
  }

  function scrapeDom() {
    try {
      const txt = (document.body && document.body.innerText) || "";
      if (txt.length < 60) return;
      const hub = loadHub();
      let changed = false;

      let udObj = null;
      const reUd = /(\d{1,4})\s*[:：]\s*(\d{1,4})\s*[:：]\s*(\d{1,4})/g;
      let tm;
      while ((tm = reUd.exec(txt)) !== null) {
        const u = +tm[1], f = +tm[2], d = +tm[3], tot = u + f + d;
        if (tot >= 1000 && tot <= 8000) { udObj = { up: u, flat: f, dn: d }; break; }
      }
      const mMed = txt.match(/中位\s*([-+]?\d+(?:\.\d+)?)\s*\x25/);
      const mMf = txt.match(/主力净流入[\s\S]{0,40}?([-+]?\d+(?:\.\d+)?)\s*亿[\s\S]{0,35}?同比昨日\s*([-+]?\d+(?:\.\d+)?)\s*亿/);
      const mAmt = txt.match(/成交额[\s\S]{0,40}?(\d+(?:\.\d+)?)\s*亿[\s\S]{0,35}?同比昨日\s*([-+]?\d+(?:\.\d+)?)\s*亿/);
      if (udObj || mMed || mMf || mAmt) {
        const cm = Object.assign({}, hub.m || {});
        if (udObj) { cm.up = udObj.up; cm.flat = udObj.flat; cm.dn = udObj.dn; }
        if (mMed) cm.med = r2(+mMed[1]);
        if (mMf) { cm.mf = r2(+mMf[1]); cm.mfd = r2(+mMf[2]); }
        if (mAmt) { cm.amt = r2(+mAmt[1]); cm.amtd = r2(+mAmt[2]); }
        hub.m = cm; changed = true;
      }

      if (txt.includes("美股") && (txt.includes("AI算力") || txt.includes("半导体") || txt.includes("夜盘") || txt.includes("盘后"))) {
        const usArr = [];
        for (let i = 0; i < US_KEYS.length; i++) {
          const k = US_KEYS[i];
          const reUs = new RegExp(k + "[\\s▲▼]{0,12}([-+]?\\d+(?:\\.\\d+)?)\\s*\\x25");
          const um = txt.match(reUs);
          if (um) usArr.push({ n: k, p: r2(+um[1]) });
        }
        if (usArr.length >= 2) { hub.us = usArr; changed = true; }
      }

      if (txt.includes("涨停") && (txt.includes("炸板") || txt.includes("连板") || txt.includes("封板") || txt.includes("时刻表"))) {
        const zp = {};
        const mZbRate = txt.match(/(?:动态)?(?:炸板率|破板率)[^\d]{0,8}(\d+(?:\.\d+)?)\s*\x25/);
        if (mZbRate) zp.rate = r1(+mZbRate[1]);
        else {
          const mFbRate = txt.match(/(?:^|[^首1一2二3三4四5五板])(?:涨停)?封板率[^\d]{0,8}(\d+(?:\.\d+)?)\s*\x25/);
          if (mFbRate && +mFbRate[1] <= 100) zp.rate = r1(100 - +mFbRate[1]);
        }
        const mZt = txt.match(/(?:^|[\s|｜])(?:当前封板|涨停家数|涨停数|涨停|封板)\s*[:：]?\s*(\d{1,3})\s*(?:家|只)?/);
        if (mZt && +mZt[1] <= 500) zp.zt = +mZt[1];
        const mZb = txt.match(/(?:炸板家数|炸板数|炸板|破板|曾封板|曾涨停)\s*[:：]?\s*(\d{1,3})\s*(?:家|只)?/);
        if (mZb && +mZb[1] <= 500) zp.zb = +mZb[1];
        const mMax = txt.match(/(?:最高板|最高连板|连板高度|空间板)[^\d]{0,8}(\d{1,2})\s*板/);
        if (mMax && +mMax[1] >= 1 && +mMax[1] <= 30) zp.max = +mMax[1];
        else if (txt.includes("连板") || txt.includes("时刻表") || location.pathname.includes("rank")) {
          const reB = /(\d{1,2})\s*连?板/g;
          let bm, mx = 0;
          while ((bm = reB.exec(txt)) !== null) {
            const v = +bm[1];
            if (v >= 1 && v <= 25 && v > mx) mx = v;
          }
          if (mx >= 1) zp.max = mx;
        }
        const mR1 = txt.match(/(?:首板|1板|一板)[^\n]{0,16}封板率[^\d]{0,6}(\d+(?:\.\d+)?)\s*\x25/);
        if (mR1 && +mR1[1] <= 100) zp.r1 = r1(+mR1[1]);
        const lbObj = {};
        const reLb1 = /(首|1|一|2|二|3|三|4|四|5|五)\s*连?板[^\n]{0,18}?封?(\d{1,3})\s*[\/／]\s*曾?(\d{1,3})/g;
        let lm;
        while ((lm = reLb1.exec(txt)) !== null) {
          const lv = cnBoardToNum(lm[1]), a = +lm[2], b = +lm[3];
          if (lv >= 1 && lv <= 5 && b > 0 && a <= b && b <= 400) lbObj[String(lv)] = [a, b];
        }
        const reLb2 = /(首|1|一|2|二|3|三|4|四|5|五)\s*连?板[^\n]{0,16}?(\d{1,3})\s*(?:家|只|封)[^\n]{0,12}?(?:炸|破|曾)[^\d]{0,4}(\d{1,3})/g;
        while ((lm = reLb2.exec(txt)) !== null) {
          const lv = cnBoardToNum(lm[1]), a = +lm[2], b = +lm[3];
          if (lv >= 1 && lv <= 5 && !lbObj[String(lv)] && (a + b) > 0 && (a + b) <= 400) lbObj[String(lv)] = [a, a + b];
        }
        if (Object.keys(lbObj).length) zp.lb = lbObj;
        if (Object.keys(zp).length && mergeZ(hub, zp)) changed = true;
      }

      if (txt.includes("板块资金排名")) {
        const re = /(?:^|\n)\s*(\d{1,2})\s+([\u4e00-\u9fa5A-Za-z0-9ⅠⅡ]{2,12})\s+([-+]?\d+(?:\.\d+)?)\s*\x25\s+([-+]?\d+(?:\.\d+)?)\s*亿\s+(\d+)\s*只(?:\s+(\d{1,2})(?=\s|$))?/g;
        const arr = [];
        let sm;
        while ((sm = re.exec(txt)) !== null) {
          arr.push({ n: sm[2].replace(/[ⅠⅡ]+$/g, ""), p: r2(+sm[3]), f: r2(+sm[4]), zt: sm[6] ? +sm[6] : 0 });
        }
        if (arr.length >= 3) {
          const top = arr.filter(x => x.f > 0).sort((a, b) => b.f - a.f).slice(0, 8);
          const bot = arr.filter(x => x.f < 0).sort((a, b) => a.f - b.f).slice(0, 5);
          if (top.length) { hub.top = top; changed = true; }
          if (bot.length) { hub.bot = bot; changed = true; }
        }
      }
      if ((!hub.bot || hub.bot.length < 3) && txt.includes("主力净流入")) {
        const re = /([\u4e00-\u9fa5]{2,8})\s*(-\d+(?:\.\d+)?)\s*亿/g;
        const mp = {};
        let nm;
        while ((nm = re.exec(txt)) !== null) {
          const bn = nm[1].trim(), bv = r2(+nm[2]);
          if (/净流入|同比|成交额|主力/.test(bn) || bv >= -2) continue;
          if (!mp[bn] || bv < mp[bn].f) mp[bn] = { n: bn, p: null, f: bv };
        }
        const neg = Object.values(mp).sort((a, b) => a.f - b.f).slice(0, 5);
        if (neg.length >= 2) { hub.bot = neg; changed = true; }
      }
      if (txt.includes("新粉") && txt.includes("铁粉")) {
        const re = /((?:[↑↓]\s*\d+)\s+)?((?:60|00|30|68)\d{4})\s+([\u4e00-\u9fa5A-Za-z0-9*]{2,8})\s+(?:#\s+)?\d+(?:\.\d+)?\s+([-+]?\d+(?:\.\d+)?)\s*\x25\s+新粉\s*(\d+(?:\.\d+)?)\s*\x25/g;
        const arr = [];
        let hm;
        let idx = 1;
        while ((hm = re.exec(txt)) !== null) {
          arr.push({ rk: idx++, c: hm[2], n: hm[3], p: r2(+hm[4]), nf: r2(+hm[5]), rc: (hm[1] || "").replace(/\s+/g, "") });
        }
        if (arr.length >= 5) { hub.hot = arr.slice(0, 20); changed = true; }
      }
      if (changed) { saveHub(hub); updateBadge(); }
    } catch (_) {}
  }

  // ==================== 二、网络请求拦截嗅探（同时抓 URL token / 请求头 Authorization / 响应包 token / Cookie sessionid） ====================
  const rawFetch = window.fetch.bind(window);
  window.fetch = function () {
    let u = "";
    try {
      syncAndRestoreSessionCookie();
      u = typeof arguments[0] === "string" ? arguments[0] : (arguments[0] && arguments[0].url) || "";
      const m = u.match(/[?&](?:token|access_token)=([a-zA-Z0-9_.-]{16,128})/);
      if (m) saveTokenEverywhere(m[1]);
      const opts = arguments[1] || {};
      if (opts && opts.headers) {
        const hdr = opts.headers;
        const auth = (typeof hdr.get === "function")
          ? (hdr.get("authorization") || hdr.get("token") || hdr.get("x-token"))
          : (hdr.Authorization || hdr.authorization || hdr.token || hdr.Token);
        if (auth) {
          const clean = String(auth).replace(/^Bearer\s+/i, "").trim();
          if (/^[a-zA-Z0-9_.-]{16,128}$/.test(clean)) saveTokenEverywhere(clean);
        }
      }
    } catch (_) {}
    const p = rawFetch.apply(window, arguments);
    try {
      if (u && u.includes("ossec.cn") && !u.includes("gray_money")) {
        p.then(res => { if (res && res.ok) res.clone().json().then(j => inspectJson(u, j)).catch(() => {}); }).catch(() => {});
      }
    } catch (_) {}
    return p;
  };

  const rawXhrOpen = XMLHttpRequest.prototype.open;
  XMLHttpRequest.prototype.open = function (method, url) {
    try {
      syncAndRestoreSessionCookie();
      this._lwU = String(url || "");
      const m = this._lwU.match(/[?&](?:token|access_token)=([a-zA-Z0-9_.-]{16,128})/);
      if (m) saveTokenEverywhere(m[1]);
    } catch (_) {}
    return rawXhrOpen.apply(this, arguments);
  };

  const rawXhrSetHdr = XMLHttpRequest.prototype.setRequestHeader;
  XMLHttpRequest.prototype.setRequestHeader = function (k, v) {
    try {
      if (/^(?:authorization|token|x-token|x-auth-token)$/i.test(String(k || ""))) {
        const clean = String(v || "").replace(/^Bearer\s+/i, "").trim();
        if (/^[a-zA-Z0-9_.-]{16,128}$/.test(clean)) saveTokenEverywhere(clean);
      }
    } catch (_) {}
    return rawXhrSetHdr.apply(this, arguments);
  };

  const rawXhrSend = XMLHttpRequest.prototype.send;
  XMLHttpRequest.prototype.send = function () {
    try {
      const u = this._lwU || "";
      if (u.includes("ossec.cn") && !u.includes("gray_money")) {
        this.addEventListener("load", function () {
          try {
            const rt = (this.responseText || "").trim();
            if (rt.startsWith("{") || rt.startsWith("[")) inspectJson(u, JSON.parse(rt));
          } catch (_) {}
        });
      }
    } catch (_) {}
    return rawXhrSend.apply(this, arguments);
  };

  function sniffToken() {
    const sid = syncAndRestoreSessionCookie();
    let t = "";
    try {
      const hRaw = (location.hash || "").replace(/^#/, "");
      const qRaw = (location.search || "").replace(/^\?/, "");
      const pH = new URLSearchParams(hRaw);
      const pQ = new URLSearchParams(qRaw);
      t = (pH.get("dwl_tok") || pQ.get("dwl_tok") || pH.get("token") || pQ.get("token") || "").trim();
    } catch (_) {}

    if (!t) {
      try {
        const p = performance.getEntriesByType("resource") || [];
        for (let i = p.length - 1; i >= 0; i--) {
          const m = String(p[i].name || "").match(/[?&](?:token|access_token)=([a-zA-Z0-9_.-]{16,128})/);
          if (m) { t = m[1]; break; }
        }
      } catch (_) {}
    }
    if (!t) {
      try {
        const cm = String(document.cookie || "").match(/(?:^|;\s*)(?:token|access_token|lw_token)=([a-zA-Z0-9_.-]{16,128})/i);
        if (cm) t = cm[1];
      } catch (_) {}
    }
    if (!t) {
      for (const st of [localStorage, sessionStorage]) {
        try {
          for (let i = 0; i < st.length; i++) {
            const k = st.key(i) || "";
            if (k === SID_KEY) continue;
            const v = String(st.getItem(k) || "");
            if (/token/i.test(k) && /^[a-zA-Z0-9_.-]{16,128}$/.test(v.trim())) { t = v.trim(); break; }
            const vm = v.match(/"(?:token|access_token)"\s*:\s*"([a-zA-Z0-9_.-]{16,128})"/i);
            if (vm) { t = vm[1]; break; }
          }
        } catch (_) {}
        if (t) break;
      }
    }
    if (t) {
      saveTokenEverywhere(t);
      return t;
    }
    try {
      const savedTok = String(localStorage.getItem(TOKEN_KEY) || "").trim();
      if (savedTok.length >= 16) return savedTok;
    } catch (_) {}
    // 若暂未嗅探到独立 token，直接用 32 位 sessionid 兜底请求（同时携带 credentials: "include" 自动走 sessionid Cookie）
    if (sid && sid.length >= 16) return sid;
    return "";
  }

  function parseTaskFromUrl() {
    const h = (location.hash || "").replace(/^#/, "");
    const q = (location.search || "").replace(/^\?/, "");
    const raw = h.includes("dwl_codes=") ? h : (q.includes("dwl_codes=") ? q : "");
    if (!raw) return null;
    const params = new URLSearchParams(raw);
    const codes = (params.get("dwl_codes") || "").split(",").map(s => s.trim()).filter(s => /^\d{6}$/.test(s));
    const backUrl = (params.get("dwl_back") || "").trim() || DEFAULT_BACK;
    const urlTok = (params.get("dwl_tok") || "").trim();
    const urlSid = (params.get("dwl_sid") || "").trim();
    if (urlTok && urlTok.length >= 16) saveTokenEverywhere(urlTok);
    if (urlSid && urlSid.length >= 16) {
      try { localStorage.setItem(SID_KEY, urlSid); } catch (_) {}
      writePersistentSidCookie(urlSid);
    }
    if (!codes.length) return null;
    const task = { codes, backUrl };
    try {
      localStorage.setItem("DWL_LAST_CODES", JSON.stringify(codes));
      localStorage.setItem("DWL_BACK_URL", backUrl);
      sessionStorage.setItem("DWL_PENDING_TASK", JSON.stringify(task));
    } catch (_) {}
    return task;
  }

  function fetchWithTimeout(url, opts, ms) {
    return Promise.race([
      rawFetch(url, opts),
      new Promise((_, reject) => setTimeout(() => reject(new Error("超时")), ms))
    ]);
  }
  async function fetchJsonFast(url, ms) {
    const t = ms || 6500;
    try { return await (await fetchWithTimeout(url, { credentials: "include" }, t)).json(); }
    catch (_) { return await (await fetchWithTimeout(url, { credentials: "omit" }, t)).json(); }
  }
  async function refreshHub(tok) {
    scrapeDom();
    const cur = loadHub();
    try {
      const uniq = Array.from(new Set(Object.values(JSON.parse(localStorage.getItem(URL_KEY) || "{}")).filter(Boolean)));
      if (uniq.length && !(cur.m && cur.z && cur.top.length && cur.hot.length && Date.now() - cur.ms < 120000)) {
        await Promise.all(uniq.map(async u => {
          try {
            const fu = (tok && /[?&]token=/.test(u)) ? u.replace(/([?&]token=)[^&]+/, `$1${encodeURIComponent(tok)}`) : u;
            const j = await fetchJsonFast(fu, 2500);
            if (j) inspectJson(fu, j);
          } catch (_) {}
        }));
      }
    } catch (_) {}
    return loadHub();
  }
  function packHub(h) {
    if (!h || !(h.m || h.z || (h.us && h.us.length) || (h.top && h.top.length) || (h.bot && h.bot.length) || (h.hot && h.hot.length))) return "";
    const hotMin = (h.hot || []).slice(0, 20).map(x => {
      const o = { rk: x.rk, c: x.c, n: x.n, p: x.p, nf: x.nf };
      if (x.rc) o.rc = x.rc;
      return o;
    });
    return JSON.stringify({ d: h.d, ts: h.ts, m: h.m || null, z: h.z || null, us: (h.us || []).slice(0, 6), top: (h.top || []).slice(0, 8), bot: (h.bot || []).slice(0, 5), hot: hotMin });
  }
  function pickFund(j) {
    const src = (j && typeof j.data === "object" && j.data) ? j.data : (j || {});
    const line = Array.isArray(src.gray_money_line) ? src.gray_money_line : (Array.isArray(j.gray_money_line) ? j.gray_money_line : []);
    const last = line.length ? line[line.length - 1] : {};
    let mp = pickVal(src, ["plain_money", "mingpan"]);
    if (mp === undefined) mp = pickVal(last, ["plain_money", "mingpan"]);
    let ap = pickVal(src, ["gray_money", "dark_money", "anpan"]);
    if (ap === undefined) ap = pickVal(last, ["gray_money", "dark_money", "anpan"]);
    let tot = pickVal(src, ["total_money", "total"]);
    if (mp === undefined && ap === undefined) {
      for (const [k, v] of Object.entries(src)) {
        if (typeof v === "number" && /plain|ming/i.test(k)) mp = v;
        if (typeof v === "number" && /gray|dark|an/i.test(k)) ap = v;
        if (typeof v === "number" && /total|all|sum/i.test(k)) tot = v;
      }
    }
    const toWan = x => (x === undefined || x === null || x === "") ? null : (isFinite(Number(x)) ? Number(x) / 10000 : null);
    let mpW = toWan(mp), apW = toWan(ap), totW = toWan(tot);
    if (mpW !== null && apW === null && totW !== null) apW = totW - mpW;
    if (apW !== null && mpW === null && totW !== null) mpW = totW - apW;
    return { mpW, apW };
  }

  async function runGrab(codes, backUrl, btn, tokRow) {
    if (isRunning) return;
    let tok = sniffToken();
    if (!tok) { await new Promise(r => setTimeout(r, 800)); tok = sniffToken(); }
    if (!tok) {
      if (tokRow) tokRow.style.display = "flex";
      if (btn) btn.textContent = "⚠️ 扫码登录1次或查1只票";
      return;
    }
    if (tokRow) tokRow.style.display = "none";
    isRunning = true;
    if (btn) btn.disabled = true;
    try {
      let targetCodes = Array.isArray(codes) && codes.length ? codes : [];
      if (!targetCodes.length) {
        try {
          const r = await fetchWithTimeout(DEFAULT_BACK + "data.json?_=" + Date.now(), {}, 5000);
          const j = await r.json();
          if (j && Array.isArray(j.rows) && j.rows.length) targetCodes = j.rows.map(x => String(x.code).trim()).filter(Boolean);
        } catch (_) {}
      }
      if (!targetCodes.length) { try { targetCodes = JSON.parse(localStorage.getItem("DWL_LAST_CODES") || "[]"); } catch (_) {} }
      if (!targetCodes.length) { if (btn) btn.textContent = "⚠️ 请从驾驶舱点「刷新暗盘」"; return; }

      const hubP = refreshHub(tok).catch(() => loadHub());
      const total = targetCodes.length;
      const results = new Array(total);
      let doneCnt = 0, okCnt = 0, authErr = false, firstErr = "", cursor = 0;
      if (btn) btn.textContent = `⚡ 稳态抓数 (0/${total})`;

      async function worker() {
        while (cursor < total && !authErr) {
          const idx = cursor++;
          const c = targetCodes[idx];
          let grabbed = false;
          for (let att = 1; att <= 2; att++) {
            try {
              const url = `https://api.ossec.cn/v1/stock/gray_money?token=${encodeURIComponent(tok)}&keyword=${encodeURIComponent(c)}&days=1`;
              const j = await fetchJsonFast(url, 6500);
              const msgStr = String((j && j.msg) || "");
              if (j && (j.code === 401 || /失效|过期|未登录|无效token/i.test(msgStr))) {
                authErr = true;
                firstErr = msgStr || "登录已到期";
                break;
              }
              // 403 是并发限流，绝不删 Token！退避等待 900ms 重试即可
              if (j && j.code === 403) {
                firstErr = msgStr || "接口限流403";
                await new Promise(r => setTimeout(r, 900));
                continue;
              }
              const { mpW, apW } = pickFund(j);
              if (mpW !== null || apW !== null) {
                okCnt++;
                results[idx] = `${c},${mpW !== null ? mpW.toFixed(2) : ""},${apW !== null ? apW.toFixed(2) : ""}`;
                grabbed = true;
                break;
              } else {
                if (!firstErr) firstErr = msgStr || "空数据";
                results[idx] = `${c},,`;
                grabbed = true;
                break;
              }
            } catch (e) {
              if (!firstErr) firstErr = (e && e.message) || "网络受阻";
              if (att < 2) await new Promise(r => setTimeout(r, 600));
            }
          }
          if (!grabbed && !authErr) results[idx] = `${c},ERR,ERR`;
          doneCnt++;
          if (btn && !authErr) btn.textContent = `⚡ 稳态抓数 (${doneCnt}/${total})`;
          await new Promise(r => setTimeout(r, 160));
        }
      }

      const workers = [];
      for (let w = 0; w < Math.min(CONCURRENCY, total); w++) workers.push(worker());
      await Promise.all(workers);
      const hub = await hubP;

      if (authErr) {
        // 如果刚才只是拿 sessionid 当 token 试探报401，但页面其实已登录，只清 token 不乱删有效 sessionid，提示查1只票即可捕获真 token
        try { localStorage.removeItem(TOKEN_KEY); } catch (_) {}
        if (tokRow) tokRow.style.display = "flex";
        if (btn) btn.textContent = `⚠️ ${firstErr}，点页面搜索查1只票后重试`;
        return;
      }
      if (okCnt === 0) { if (btn) btn.textContent = `❌ 未抓到(${firstErr})，点我重试`; return; }

      const cleanList = results.filter(Boolean);
      const hubStr = packHub(hub);
      try { await navigator.clipboard.writeText(cleanList.join("\n")); } catch (_) {}
      try { sessionStorage.removeItem("DWL_PENDING_TASK"); } catch (_) {}
      if (btn) btn.textContent = `✅ 秒抓 ${okCnt}/${total}只${hubStr ? "+中枢" : ""}，回驾驶舱...`;

      const curSid = syncAndRestoreSessionCookie();
      const curTok = (() => { try { return String(localStorage.getItem(TOKEN_KEY) || tok || "").trim(); } catch (_) { return tok; } })();
      const dest = (backUrl || localStorage.getItem("DWL_BACK_URL") || DEFAULT_BACK).split("#")[0];
      const parts = [`dwl_lw=${encodeURIComponent(cleanList.join(";"))}`];
      if (hubStr) parts.push(`dwl_hub=${encodeURIComponent(hubStr)}`);
      if (curTok && curTok.length >= 16) parts.push(`dwl_tok=${encodeURIComponent(curTok)}`);
      if (curSid && curSid.length >= 16) parts.push(`dwl_sid=${encodeURIComponent(curSid)}`);
      setTimeout(() => { location.href = `${dest}#${parts.join("&")}`; }, 320);
    } finally {
      isRunning = false;
      if (btn) btn.disabled = false;
    }
  }

  function pushHubOnly() {
    scrapeDom();
    const s = packHub(loadHub());
    if (!s) return alert("尚未捕获今日中枢：请点底部「行情」扫一眼资金流向/涨停时刻表/美股！");
    const curSid = syncAndRestoreSessionCookie();
    const curTok = sniffToken();
    const parts = [`dwl_hub=${encodeURIComponent(s)}`];
    if (curTok && curTok.length >= 16) parts.push(`dwl_tok=${encodeURIComponent(curTok)}`);
    if (curSid && curSid.length >= 16) parts.push(`dwl_sid=${encodeURIComponent(curSid)}`);
    location.href = `${(localStorage.getItem("DWL_BACK_URL") || DEFAULT_BACK).split("#")[0]}#${parts.join("&")}`;
  }

  function updateBadge() {
    try {
      const b = document.getElementById("lwHubBadge");
      const hb = document.getElementById("lwHubOnlyBtn");
      if (!b) return;
      const h = loadHub();
      const okM = !!(h.m && (h.m.mf != null || h.m.up != null));
      const okS = !!((h.top && h.top.length) || (h.bot && h.bot.length));
      const okH = !!(h.hot && h.hot.length);
      const okZ = !!(h.z && (h.z.rate != null || h.z.zt != null || h.z.max != null));
      const okU = !!(h.us && h.us.length);
      const cnt = (okM ? 1 : 0) + (okS ? 1 : 0) + (okH ? 1 : 0) + (okZ ? 1 : 0) + (okU ? 1 : 0);
      const hasAuth = !!(sniffToken() || syncAndRestoreSessionCookie());
      b.textContent = `${hasAuth ? "🔑锁死" : "🔍待登"} | 宏观${okM ? "✓" : "·"} 板块${okS ? "✓" : "·"} 热榜${okH ? "✓" : "·"} 情绪${okZ ? "✓" : "·"} 美股${okU ? "✓" : "·"}`;
      b.style.background = cnt >= 4 ? "rgba(6,95,70,0.92)" : (hasAuth ? "rgba(30,58,138,0.92)" : "rgba(15,23,42,0.88)");
      if (hb) hb.style.display = cnt > 0 ? "inline-block" : "none";
    } catch (_) {}
  }

  function mountUI() {
    const root = document.documentElement || document.body;
    if (!root || document.getElementById("lwPanelBox")) return;

    const box = document.createElement("div");
    box.id = "lwPanelBox";
    box.style.cssText = "position:fixed;left:12px;bottom:105px;z-index:2147483647;display:flex;flex-direction:column;align-items:flex-start;gap:6px;pointer-events:auto;";

    const badge = document.createElement("div");
    badge.id = "lwHubBadge";
    badge.textContent = "📡 中枢: 宏观· 板块· 热榜· 情绪· 美股·";
    badge.style.cssText = "background:rgba(15,23,42,0.88);color:#e2e8f0;border:1px solid #f59e0b;border-radius:999px;padding:4px 10px;font-size:11px;font-weight:700;cursor:pointer;";
    badge.onclick = () => { scrapeDom(); updateBadge(); };

    const tokRow = document.createElement("div");
    tokRow.id = "lwTokRow";
    tokRow.style.cssText = "display:none;background:#fff;padding:7px 8px;border-radius:10px;box-shadow:0 4px 14px rgba(0,0,0,0.25);border:1px solid #cbd5e1;gap:6px;align-items:center;";
    tokRow.innerHTML = `<input id="lwTokInp" type="text" placeholder="可选：贴32位token/sessionid" style="width:155px;padding:5px 7px;font-size:12px;border:1px solid #94a3b8;border-radius:6px;color:#000;"><button id="lwTokOk" style="background:#2563eb;color:#fff;border:none;border-radius:6px;padding:5px 10px;font-size:12px;font-weight:bold;">锁死</button>`;

    const row = document.createElement("div");
    row.style.cssText = "display:flex;align-items:center;gap:6px;";

    const btn = document.createElement("button");
    btn.id = "lwAutoBtn";
    btn.textContent = "⚡ 极速抓全池";
    btn.style.cssText = "background:#0d9488;color:#fff;border:2px solid #fff;border-radius:999px;padding:9px 14px;font-size:12.5px;font-weight:bold;box-shadow:0 4px 14px rgba(0,0,0,0.35);cursor:pointer;";

    const hubBtn = document.createElement("button");
    hubBtn.id = "lwHubOnlyBtn";
    hubBtn.textContent = "📡 传中枢";
    hubBtn.style.cssText = "display:none;background:#1d4ed8;color:#fff;border:2px solid #fff;border-radius:999px;padding:8px 11px;font-size:12px;font-weight:bold;box-shadow:0 4px 14px rgba(0,0,0,0.35);cursor:pointer;";
    hubBtn.onclick = pushHubOnly;

    const backBtn = document.createElement("button");
    backBtn.textContent = "← 回舱";
    backBtn.style.cssText = "background:#1e293b;color:#facc15;border:1.5px solid #facc15;border-radius:999px;padding:8px 11px;font-size:12px;font-weight:bold;cursor:pointer;";
    backBtn.onclick = () => { location.href = localStorage.getItem("DWL_BACK_URL") || DEFAULT_BACK; };

    row.appendChild(btn);
    row.appendChild(hubBtn);
    row.appendChild(backBtn);
    box.appendChild(badge);
    box.appendChild(tokRow);
    box.appendChild(row);
    root.appendChild(box);

    document.getElementById("lwTokOk").onclick = () => {
      const v = document.getElementById("lwTokInp").value.trim().replace(/^sessionid=/i, "");
      if (v) {
        saveTokenEverywhere(v);
        try { localStorage.setItem(SID_KEY, v); } catch (_) {}
        writePersistentSidCookie(v);
        tokRow.style.display = "none";
        btn.click();
      }
    };
    btn.onclick = () => {
      let pending = null;
      try { pending = JSON.parse(sessionStorage.getItem("DWL_PENDING_TASK") || "null"); } catch (_) {}
      runGrab(pending && pending.codes, pending && pending.backUrl, btn, tokRow);
    };

    updateBadge();
    if (!autoTriggered) {
      const task = parseTaskFromUrl() || (() => {
        try { return JSON.parse(sessionStorage.getItem("DWL_PENDING_TASK") || "null"); } catch (_) {}
      })();
      if (task && task.codes && task.codes.length) {
        autoTriggered = true;
        setTimeout(() => runGrab(task.codes, task.backUrl, btn, tokRow), 650);
      }
    }
  }

  parseTaskFromUrl();
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", mountUI);
  } else {
    mountUI();
  }
  setInterval(() => { syncAndRestoreSessionCookie(); sniffToken(); mountUI(); scrapeDom(); updateBadge(); }, 1500);
})();
