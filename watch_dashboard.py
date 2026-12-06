<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
  <title>🧭 双系统实战驾驶舱 · 四核波段 × 首板起爆 × 一键诊股</title>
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
    /* =========================================================================
       5 套高定镜面鎏金皮肤体系（金光闪闪 · 金属拉丝高光 · 绝不暗糟糟）
       ① 🖤 黑金尊享  ② ❤️‍🔥 绯红黑曜(红黑)  ③ 🌌 蓝金私行  ④ 💚 墨玉鎏金  ⑤ 🤍 象牙鎏金
       首页 + 详情页 + 放大图 + 全部弹窗 100% 统一高定变量驱动！
       ========================================================================= */
    :root, html[data-theme="obsidian_gold"] {
      --bg-canvas: #07080d;
      --bg-canvas-glow: radial-gradient(ellipse at 18% 0%, rgba(255, 212, 102, 0.14) 0%, transparent 52%), radial-gradient(ellipse at 88% 12%, rgba(217, 158, 38, 0.10) 0%, transparent 48%);
      --bg-card: #111521;
      --bg-card-2: #171d2e;
      --bg-elev: #20283d;
      --border: rgba(248, 206, 104, 0.36);
      --border-strong: rgba(255, 226, 140, 0.78);
      --border-subtle: rgba(248, 206, 104, 0.16);
      --bevel-top: rgba(255, 236, 179, 0.42);
      --txt-1: #ffffff;
      --txt-2: #e5dec9;
      --txt-3: #a89f87;
      --gold: #ffe082;
      --gold-dim: #eab308;
      --gold-grad: linear-gradient(135deg, #fff3c4 0%, #f6c445 48%, #c98a14 100%);
      --gold-glow: 0 4px 18px rgba(246, 196, 69, 0.34), inset 0 1px 0 rgba(255, 255, 255, 0.68);
      --gold-text-on: #161003;
      --card-sheen: linear-gradient(155deg, rgba(255, 224, 130, 0.13) 0%, rgba(255, 255, 255, 0.03) 34%, rgba(17, 21, 33, 0) 70%);
      --nav-bg: #0b0e17;
      --nav-active-bg: linear-gradient(135deg, #fff2be 0%, #f5c242 52%, #c98a14 100%);
      --nav-active-txt: #161003;
      --th-bg: #0d111c;
      --row-bg: #111521;
      --row-buy-bg: rgba(16, 185, 129, 0.18);
      --row-hold-bg: rgba(56, 189, 248, 0.18);
      --row-warn-bg: rgba(245, 158, 11, 0.18);
      --row-stop-bg: rgba(239, 68, 68, 0.22);
      --up: #ff4d5a;
      --down: #22e58b;
      --modal-bg: #121726;
      --modal-border: rgba(255, 220, 122, 0.55);
      --input-bg: #090c14;
      --input-txt: #ffffff;
      --pill-bg: #182033;
      --pill-txt: #f5ebd1;
      --shadow-card: 0 10px 30px rgba(0, 0, 0, 0.52);
      --sec-hold-bg: linear-gradient(90deg, #163159, #1d4ed8);
      --sec-gold-bg: linear-gradient(90deg, #2b200a, #4a350e 65%, #2b200a);
      --sec-watch-bg: linear-gradient(90deg, #171e30, #1f2940);
      --chip-gray-bg: rgba(255, 232, 163, 0.10);
      --chip-gray-txt: #e2e8f0;
      --chip-gray-bd: rgba(255, 232, 163, 0.22);
      --btn-muted-bg: #1f283d;
      --btn-muted-txt: #e5e7eb;
      --detail-bg-solid: #0c101a;
      --detail-card: #131929;
      --detail-card-2: #182136;
    }

    /* ❤️‍🔥 新增第2套高定主推：绯红黑曜（法拉利/AMG/莱卡级红黑金属奢华质感） */
    html[data-theme="crimson_black"] {
      --bg-canvas: #090507;
      --bg-canvas-glow: radial-gradient(ellipse at 16% 0%, rgba(255, 42, 75, 0.20) 0%, transparent 52%), radial-gradient(ellipse at 86% 14%, rgba(255, 204, 102, 0.11) 0%, transparent 48%);
      --bg-card: #150b10;
      --bg-card-2: #1f1017;
      --bg-elev: #2b1620;
      --border: rgba(255, 68, 96, 0.42);
      --border-strong: rgba(255, 112, 134, 0.82);
      --border-subtle: rgba(255, 82, 110, 0.18);
      --bevel-top: rgba(255, 138, 158, 0.52);
      --txt-1: #ffffff;
      --txt-2: #f3dce2;
      --txt-3: #b8949e;
      --gold: #ff6b81;
      --gold-dim: #e11d48;
      --gold-grad: linear-gradient(135deg, #ff758f 0%, #ef233c 48%, #a4061f 100%);
      --gold-glow: 0 4px 20px rgba(239, 35, 60, 0.42), inset 0 1px 0 rgba(255, 210, 218, 0.65);
      --gold-text-on: #ffffff;
      --card-sheen: linear-gradient(155deg, rgba(255, 59, 92, 0.16) 0%, rgba(255, 214, 122, 0.04) 36%, rgba(21, 11, 16, 0) 72%);
      --nav-bg: #0d0609;
      --nav-active-bg: linear-gradient(135deg, #ff5c77 0%, #d90429 58%, #9b0520 100%);
      --nav-active-txt: #ffffff;
      --th-bg: #11080c;
      --row-bg: #150b10;
      --row-buy-bg: rgba(16, 185, 129, 0.18);
      --row-hold-bg: rgba(56, 189, 248, 0.18);
      --row-warn-bg: rgba(245, 158, 11, 0.18);
      --row-stop-bg: rgba(239, 35, 60, 0.28);
      --up: #ff4d63;
      --down: #22e58b;
      --modal-bg: #170c12;
      --modal-border: rgba(255, 86, 112, 0.62);
      --input-bg: #0c0508;
      --input-txt: #ffffff;
      --pill-bg: #24121a;
      --pill-txt: #ffe4ea;
      --shadow-card: 0 10px 30px rgba(0, 0, 0, 0.58);
      --sec-hold-bg: linear-gradient(90deg, #1b2d52, #2563eb);
      --sec-gold-bg: linear-gradient(90deg, #3b0a17, #6b0f24 55%, #300812);
      --sec-watch-bg: linear-gradient(90deg, #1f1017, #2e1722);
      --chip-gray-bg: rgba(255, 120, 145, 0.12);
      --chip-gray-txt: #f5d8df;
      --chip-gray-bd: rgba(255, 120, 145, 0.26);
      --btn-muted-bg: #2b1620;
      --btn-muted-txt: #f5d8df;
      --detail-bg-solid: #0f070b;
      --detail-card: #190d13;
      --detail-card-2: #24131c;
    }

    html[data-theme="sapphire_plat"] {
      --bg-canvas: #050b18;
      --bg-canvas-glow: radial-gradient(ellipse at 20% 0%, rgba(56, 189, 248, 0.20) 0%, transparent 52%), radial-gradient(ellipse at 85% 12%, rgba(250, 204, 21, 0.10) 0%, transparent 45%);
      --bg-card: #0d182d;
      --bg-card-2: #132340;
      --bg-elev: #1a2f55;
      --border: rgba(125, 211, 252, 0.36);
      --border-strong: rgba(186, 230, 253, 0.78);
      --border-subtle: rgba(125, 211, 252, 0.18);
      --bevel-top: rgba(186, 230, 253, 0.48);
      --txt-1: #ffffff;
      --txt-2: #dbeafe;
      --txt-3: #93b4d8;
      --gold: #7dd3fc;
      --gold-dim: #38bdf8;
      --gold-grad: linear-gradient(135deg, #e0f2fe 0%, #38bdf8 48%, #0284c7 100%);
      --gold-glow: 0 4px 18px rgba(56, 189, 248, 0.38), inset 0 1px 0 rgba(255, 255, 255, 0.68);
      --gold-text-on: #041326;
      --card-sheen: linear-gradient(155deg, rgba(125, 211, 252, 0.14) 0%, rgba(255, 255, 255, 0.03) 34%, rgba(13, 24, 45, 0) 70%);
      --nav-bg: #081121;
      --nav-active-bg: linear-gradient(135deg, #bae6fd 0%, #38bdf8 52%, #2563eb 100%);
      --nav-active-txt: #031124;
      --th-bg: #0a1426;
      --row-bg: #0d182d;
      --row-buy-bg: rgba(16, 185, 129, 0.18);
      --row-hold-bg: rgba(37, 99, 235, 0.28);
      --row-warn-bg: rgba(245, 158, 11, 0.18);
      --row-stop-bg: rgba(239, 68, 68, 0.24);
      --up: #ff5768;
      --down: #34f59f;
      --modal-bg: #0f1c35;
      --modal-border: rgba(125, 211, 252, 0.56);
      --input-bg: #071020;
      --input-txt: #ffffff;
      --pill-bg: #152747;
      --pill-txt: #e0f2fe;
      --shadow-card: 0 10px 30px rgba(2, 8, 23, 0.56);
      --sec-hold-bg: linear-gradient(90deg, #102d56, #1d4ed8);
      --sec-gold-bg: linear-gradient(90deg, #10284c, #1e467a 60%, #10284c);
      --sec-watch-bg: linear-gradient(90deg, #132340, #1a3056);
      --chip-gray-bg: rgba(186, 230, 253, 0.12);
      --chip-gray-txt: #e0f2fe;
      --chip-gray-bd: rgba(186, 230, 253, 0.26);
      --btn-muted-bg: #1a2f55;
      --btn-muted-txt: #e0f2fe;
      --detail-bg-solid: #091326;
      --detail-card: #101f3a;
      --detail-card-2: #16294b;
    }

    html[data-theme="emerald_jade"] {
      --bg-canvas: #04100c;
      --bg-canvas-glow: radial-gradient(ellipse at 20% 0%, rgba(16, 185, 129, 0.20) 0%, transparent 52%), radial-gradient(ellipse at 85% 12%, rgba(245, 200, 91, 0.14) 0%, transparent 48%);
      --bg-card: #0a2019;
      --bg-card-2: #102e24;
      --bg-elev: #173e31;
      --border: rgba(245, 200, 91, 0.36);
      --border-strong: rgba(255, 224, 130, 0.78);
      --border-subtle: rgba(110, 231, 183, 0.18);
      --bevel-top: rgba(255, 232, 163, 0.44);
      --txt-1: #ffffff;
      --txt-2: #d6efe3;
      --txt-3: #8db5a4;
      --gold: #ffe082;
      --gold-dim: #d4a84e;
      --gold-grad: linear-gradient(135deg, #fff3c4 0%, #eab949 48%, #10b981 100%);
      --gold-glow: 0 4px 18px rgba(234, 185, 73, 0.34), inset 0 1px 0 rgba(255, 255, 255, 0.64);
      --gold-text-on: #051610;
      --card-sheen: linear-gradient(155deg, rgba(255, 224, 130, 0.13) 0%, rgba(16, 185, 129, 0.08) 38%, rgba(10, 32, 25, 0) 74%);
      --nav-bg: #061611;
      --nav-active-bg: linear-gradient(135deg, #fff0b8 0%, #e5b340 56%, #b8841c 100%);
      --nav-active-txt: #061611;
      --th-bg: #071913;
      --row-bg: #0a2019;
      --row-buy-bg: rgba(16, 185, 129, 0.22);
      --row-hold-bg: rgba(14, 165, 233, 0.20);
      --row-warn-bg: rgba(245, 158, 11, 0.20);
      --row-stop-bg: rgba(239, 68, 68, 0.24);
      --up: #ff5c66;
      --down: #34f59f;
      --modal-bg: #0d261e;
      --modal-border: rgba(245, 200, 91, 0.56);
      --input-bg: #061410;
      --input-txt: #ffffff;
      --pill-bg: #123328;
      --pill-txt: #ecfdf5;
      --shadow-card: 0 10px 30px rgba(0, 0, 0, 0.54);
      --sec-hold-bg: linear-gradient(90deg, #0d3b32, #0f766e);
      --sec-gold-bg: linear-gradient(90deg, #1b311d, #3e3111 60%, #1b311d);
      --sec-watch-bg: linear-gradient(90deg, #102e24, #173e31);
      --chip-gray-bg: rgba(167, 243, 208, 0.12);
      --chip-gray-txt: #e2f7ee;
      --chip-gray-bd: rgba(167, 243, 208, 0.26);
      --btn-muted-bg: #173e31;
      --btn-muted-txt: #d1fae5;
      --detail-bg-solid: #071913;
      --detail-card: #0e261e;
      --detail-card-2: #14362a;
    }

    html[data-theme="ivory_gold"] {
      --bg-canvas: #f5f0e4;
      --bg-canvas-glow: radial-gradient(ellipse at 20% 0%, rgba(245, 198, 78, 0.22) 0%, transparent 55%), radial-gradient(ellipse at 85% 15%, rgba(184, 134, 34, 0.12) 0%, transparent 50%);
      --bg-card: #fffefb;
      --bg-card-2: #faf4e6;
      --bg-elev: #f1e7d0;
      --border: #dec99c;
      --border-strong: #c9962c;
      --border-subtle: #ede1c6;
      --bevel-top: rgba(255, 255, 255, 0.92);
      --txt-1: #16130f;
      --txt-2: #4a4237;
      --txt-3: #786d5d;
      --gold: #9a6708;
      --gold-dim: #b8841c;
      --gold-grad: linear-gradient(135deg, #2d2518 0%, #5c4314 55%, #b8841c 100%);
      --gold-glow: 0 4px 14px rgba(184, 132, 28, 0.26), inset 0 1px 0 rgba(255, 236, 179, 0.5);
      --gold-text-on: #fff6d6;
      --card-sheen: linear-gradient(155deg, rgba(246, 196, 69, 0.14) 0%, rgba(255, 254, 251, 0) 50%);
      --nav-bg: #1b1711;
      --nav-active-bg: linear-gradient(135deg, #fff0b8 0%, #ebb942 55%, #c2881a 100%);
      --nav-active-txt: #1b1711;
      --th-bg: #f7efe0;
      --row-bg: #fffefb;
      --row-buy-bg: #ebf9f0;
      --row-hold-bg: #edf4ff;
      --row-warn-bg: #fef7e6;
      --row-stop-bg: #feefef;
      --up: #dc2626;
      --down: #15803d;
      --modal-bg: #fffefb;
      --modal-border: #cfa44b;
      --input-bg: #ffffff;
      --input-txt: #16130f;
      --pill-bg: #f6edd8;
      --pill-txt: #3a3226;
      --shadow-card: 0 5px 18px rgba(138, 102, 28, 0.10);
      --sec-hold-bg: linear-gradient(90deg, #1d3b68, #2563eb);
      --sec-gold-bg: linear-gradient(90deg, #261e12, #573f14 60%, #261e12);
      --sec-watch-bg: linear-gradient(90deg, #3f382e, #574e40);
      --chip-gray-bg: #f3ead6;
      --chip-gray-txt: #4a4237;
      --chip-gray-bd: #dfcda6;
      --btn-muted-bg: #efe4cc;
      --btn-muted-txt: #3a3226;
      --detail-bg-solid: #0c101a;
      --detail-card: #131929;
      --detail-card-2: #182136;
    }

    * { box-sizing: border-box; font-family: -apple-system, BlinkMacSystemFont, "SF Pro Text", "PingFang SC", "Helvetica Neue", sans-serif; -webkit-tap-highlight-color: transparent; }
    body { margin: 0; background-color: var(--bg-canvas); background-image: var(--bg-canvas-glow); background-attachment: fixed; color: var(--txt-1); padding: 9px 9px 26px 9px; transition: background-color .2s, color .2s; }
    .wrap { max-width: 1380px; margin: 0 auto; }
    .num { font-variant-numeric: tabular-nums; }

    /* ===== 全局最顶层悬浮提示条（z-index 9999，永不被遮挡） ===== */
    .toast-bar {
      display: none; position: fixed; top: 10px; left: 50%; transform: translateX(-50%);
      width: calc(100% - 20px); max-width: 680px; z-index: 9999;
      padding: 10px 13px; border-radius: 13px; font-size: 12.5px; font-weight: 700; color: #fff;
      align-items: center; justify-content: space-between; gap: 8px;
      box-shadow: 0 14px 36px rgba(0,0,0,0.58); border: 1px solid rgba(255,255,255,0.24);
    }
    .toast-bar.show { display: flex; }
    .toast-bar.busy { background: rgba(29,78,216,0.97); }
    .toast-bar.done { background: rgba(5,150,105,0.97); }
    .toast-bar.warn { background: rgba(180,83,9,0.97); }
    .toast-bar.err { background: rgba(185,28,28,0.97); }
    .toast-acts { display: flex; align-items: center; gap: 6px; flex-shrink: 0; }
    .toast-retry { border: 1px solid rgba(255,255,255,0.7); background: rgba(255,255,255,0.24); color: #fff; border-radius: 7px; padding: 3px 9px; font-size: 11.5px; font-weight: 800; cursor: pointer; display: none; }
    .toast-retry.show { display: inline-block; }
    .toast-x { border: 1px solid rgba(255,255,255,0.4); background: rgba(255,255,255,0.16); color: #fff; border-radius: 7px; padding: 3px 8px; font-size: 12px; font-weight: 800; cursor: pointer; }

    .cloud-prog-pill {
      display: none; position: fixed; top: 58px; left: 50%; transform: translateX(-50%);
      z-index: 9990; background: rgba(12,17,28,0.97); color: #fff;
      border: 1.5px solid var(--gold); border-radius: 999px; padding: 6px 14px;
      font-size: 11.8px; font-weight: 800; align-items: center; gap: 8px;
      box-shadow: 0 10px 28px rgba(0,0,0,0.52); max-width: calc(100% - 24px);
    }
    .cloud-prog-pill.show { display: flex; }
    .cloud-prog-pill.ok { border-color: #22c55e; color: #86efac; }
    .cloud-prog-pill.fail { border-color: #ef4444; color: #fca5a5; }

    /* ===== 第1层：鎏金光泽单行顶栏 ===== */
    .top-header {
      background: var(--bg-card); background-image: var(--card-sheen);
      border: 1px solid var(--border); border-radius: 15px;
      padding: 10px 13px; margin-bottom: 8px;
      box-shadow: inset 0 1px 0 var(--bevel-top), var(--shadow-card);
      display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap;
    }
    .th-left { min-width: 0; flex: 1; }
    .th-title-row { display: flex; align-items: center; gap: 7px; flex-wrap: wrap; }
    .th-title { font-size: 17px; font-weight: 900; color: var(--gold); letter-spacing: 0.4px; margin: 0; text-shadow: 0 1px 10px rgba(255,212,102,0.22); }
    .stale-badge { display: none; font-size: 10px; font-weight: 800; padding: 2px 7px; border-radius: 999px; background: rgba(217,119,6,0.22); color: #fde68a; border: 1px solid rgba(245,158,11,0.55); cursor: pointer; }
    .stale-badge.show { display: inline-flex; align-items: center; gap: 3px; }
    .th-meta { font-size: 11.3px; color: var(--txt-3); margin-top: 2px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .th-right { display: flex; align-items: center; gap: 5px; flex-shrink: 0; flex-wrap: wrap; }
    .top-chip {
      border: 1px solid var(--border); background: var(--pill-bg); color: var(--pill-txt);
      border-radius: 999px; padding: 5px 9.5px; font-size: 11.3px; font-weight: 800;
      cursor: pointer; display: inline-flex; align-items: center; gap: 4px; white-space: nowrap;
      box-shadow: inset 0 1px 0 rgba(255,255,255,0.14);
    }
    .top-chip.skin-btn { border-color: var(--border-strong); color: var(--gold); }
    .top-chip.live-on { background: rgba(22,163,74,0.20); border-color: rgba(34,229,139,0.52); color: var(--down); }
    .top-chip.live-off { opacity: 0.72; }
    .top-chip.news-hot { background: rgba(220,38,38,0.22); border-color: rgba(255,77,90,0.60); color: var(--up); }
    .top-chip.more-btn { background: var(--gold-grad); border-color: transparent; color: var(--gold-text-on); box-shadow: var(--gold-glow); }
    .news-dot {
      display: none; min-width: 15px; height: 15px; padding: 0 4px; border-radius: 999px;
      background: #ef233c; color: #fff; font-size: 9.8px; font-weight: 900;
      align-items: center; justify-content: center; line-height: 1;
    }
    .news-dot.show { display: inline-flex; }

    /* ===== 第2层：顶部精密 4 键金属拉丝指令条（选股最前 · 一键更新 · 加自选 · 刷新最后） ===== */
    .cmd-strip { display: grid; grid-template-columns: repeat(4, 1fr); gap: 7px; margin-bottom: 8px; }
    @media (max-width: 460px) { .cmd-strip { grid-template-columns: repeat(2, 1fr); gap: 6px; } }
    .cmd-btn {
      border: 1px solid var(--border); background: var(--bg-card); background-image: var(--card-sheen);
      color: var(--txt-1); border-radius: 12px; padding: 9px 9px; cursor: pointer;
      display: flex; align-items: center; justify-content: space-between; gap: 6px;
      box-shadow: inset 0 1px 0 var(--bevel-top), var(--shadow-card); transition: all .14s; text-align: left;
    }
    .cmd-btn:active { transform: scale(0.98); border-color: var(--border-strong); }
    .cmd-btn:disabled { opacity: 0.55; cursor: not-allowed; }
    .cmd-btn.accent {
      background: var(--gold-grad); border-color: transparent; color: var(--gold-text-on);
      box-shadow: var(--gold-glow);
    }
    .cmd-btn.accent .cmd-sub { color: var(--gold-text-on); opacity: 0.86; }
    .cmd-l { display: flex; align-items: center; gap: 7px; min-width: 0; }
    .cmd-ico { font-size: 16.5px; line-height: 1; flex-shrink: 0; }
    .cmd-txt { min-width: 0; }
    .cmd-lbl { font-size: 12.8px; font-weight: 900; line-height: 1.15; white-space: nowrap; }
    .cmd-sub { font-size: 10px; font-weight: 700; color: var(--txt-3); margin-top: 2px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }

    /* ===== 第3层：资产 + 动态模式 + 双总闸 鎏金光泽合体卡 ===== */
    .cockpit-card {
      background: var(--bg-card); background-image: var(--card-sheen);
      border: 1px solid var(--border); border-radius: 14px;
      padding: 10px 12px; margin-bottom: 8px;
      box-shadow: inset 0 1px 0 var(--bevel-top), var(--shadow-card);
    }
    .cc-top { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 7px; margin-bottom: 7px; }
    .cc-left-btns { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
    .cap-trigger, .mode-trigger {
      border: 1px solid var(--border-strong); background: var(--bg-card-2); color: var(--gold);
      border-radius: 9px; padding: 5px 10px; font-size: 11.8px; font-weight: 800; cursor: pointer;
      display: inline-flex; align-items: center; gap: 4px;
      box-shadow: inset 0 1px 0 rgba(255,255,255,0.16);
    }
    .mode-trigger { border-color: var(--border); color: var(--txt-1); }
    .mode-trigger .tri, .cap-trigger .tri { font-size: 9.5px; opacity: 0.85; }
    .cc-stats { font-size: 11.6px; font-weight: 700; color: var(--txt-2); display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
    .cc-track { height: 6px; border-radius: 999px; background: var(--bg-elev); overflow: hidden; margin-bottom: 8px; }
    .cc-fill { height: 100%; border-radius: 999px; background: var(--gold-grad); transition: width .25s; }
    .cc-fill.warn { background: linear-gradient(90deg, #f59e0b, #ef4444); }
    .cc-gates { display: grid; grid-template-columns: 1fr 1fr; gap: 6px; }
    @media (max-width: 679px) { .cc-gates { grid-template-columns: 1fr; gap: 5px; } }
    .gate-pill {
      border-radius: 9px; padding: 6.5px 10px; font-size: 11.4px; font-weight: 800;
      display: flex; align-items: center; justify-content: space-between; gap: 6px;
      cursor: pointer; border: 1px solid var(--border-subtle); background: var(--bg-card-2); color: var(--txt-2);
    }
    .gate-pill.ok { background: rgba(22,163,74,0.16); border-color: rgba(34,229,139,0.45); color: var(--down); }
    .gate-pill.lock { background: rgba(220,38,38,0.16); border-color: rgba(255,77,90,0.45); color: var(--up); }

    /* ===== 第4层：「📋 今日实盘作战清单」屏幕直显专栏 ===== */
    .brief-panel {
      background: var(--bg-card); background-image: var(--card-sheen);
      border: 1px solid var(--border); border-radius: 14px;
      padding: 9px 12px; margin-bottom: 9px;
      box-shadow: inset 0 1px 0 var(--bevel-top), var(--shadow-card);
    }
    .bp-hd { display: flex; justify-content: space-between; align-items: center; gap: 6px; flex-wrap: wrap; }
    .bp-title { font-size: 12.8px; font-weight: 900; color: var(--gold); display: flex; align-items: center; gap: 6px; cursor: pointer; }
    .bp-sum { font-size: 10.8px; font-weight: 700; color: var(--txt-3); }
    .bp-acts { display: flex; align-items: center; gap: 5px; }
    .bp-mini-btn {
      border: 1px solid var(--border); background: var(--bg-card-2); color: var(--txt-2);
      border-radius: 7px; padding: 3px 8px; font-size: 10.8px; font-weight: 800; cursor: pointer;
    }
    .bp-body { margin-top: 7px; padding-top: 7px; border-top: 1px dashed var(--border-subtle); display: grid; grid-template-columns: repeat(3, 1fr); gap: 7px; }
    @media (max-width: 720px) { .bp-body { grid-template-columns: 1fr; gap: 6px; } }
    .bp-col { background: var(--bg-card-2); border: 1px solid var(--border-subtle); border-radius: 10px; padding: 7px 9px; }
    .bp-col-t { font-size: 11px; font-weight: 900; color: var(--gold); margin-bottom: 4px; display: flex; justify-content: space-between; }
    .bp-line {
      font-size: 11.3px; color: var(--txt-2); line-height: 1.48; padding: 3px 0;
      border-bottom: 1px dashed var(--border-subtle); cursor: pointer; display: flex; justify-content: space-between; gap: 6px;
    }
    .bp-line:last-child { border-bottom: none; padding-bottom: 0; }
    .bp-line b { color: var(--txt-1); }
    .bp-empty { font-size: 11.2px; color: var(--txt-3); }

    .radar-strip {
      display: none; background: rgba(180,83,9,0.20);
      border: 1.2px solid rgba(251,146,60,0.62); border-radius: 12px; padding: 8px 11px; margin-bottom: 8px;
    }
    .radar-strip.show { display: block; }
    .radar-hd { font-size: 11.6px; font-weight: 900; color: #fdba74; margin-bottom: 5px; }
    .radar-items { display: flex; flex-wrap: wrap; gap: 6px; }
    .radar-chip {
      border: 1px solid rgba(251,146,60,0.52); background: var(--bg-card); color: var(--txt-1); border-radius: 8px;
      padding: 4px 9px; font-size: 11.4px; font-weight: 800; cursor: pointer;
    }
    .radar-chip.stop { border-color: rgba(255,77,90,0.68); color: var(--up); }
    .radar-chip.buy { border-color: rgba(34,229,139,0.68); color: var(--down); }

    .news-bar {
      display: none; border-radius: 11px; padding: 7px 11px; margin-bottom: 8px;
      font-size: 11.8px; font-weight: 700; cursor: pointer;
      border: 1px solid rgba(255,77,90,0.52); background: rgba(220,38,38,0.18); color: var(--up);
      align-items: center; justify-content: space-between; gap: 8px;
    }
    .news-bar.show { display: flex; }
    .news-bar.good { border-color: rgba(34,229,139,0.52); background: rgba(22,163,74,0.16); color: var(--down); }
    .news-bar.mix { border-color: var(--border-strong); background: var(--bg-card-2); color: var(--gold); }
    .news-bar-x { border: none; background: rgba(255,255,255,0.15); color: inherit; border-radius: 6px; padding: 2px 7px; font-size: 10.8px; font-weight: 800; cursor: pointer; flex-shrink: 0; }

    /* ===== 第5层：主房切换条紧贴精选好股正上方 ===== */
    .board-shell {
      background: var(--bg-card); background-image: var(--card-sheen);
      border: 1px solid var(--border); border-radius: 15px;
      padding: 9px; box-shadow: inset 0 1px 0 var(--bevel-top), var(--shadow-card);
    }
    .room-nav {
      display: grid; grid-template-columns: repeat(4, 1fr); gap: 5px;
      background: var(--nav-bg); border: 1px solid var(--border); padding: 4px; border-radius: 12px; margin-bottom: 8px;
    }
    @media (max-width: 520px) {
      .room-nav { grid-template-columns: repeat(2, 1fr); gap: 4px; }
    }
    .room-tab {
      border: none; background: transparent; color: #a3b1c6; border-radius: 8px;
      padding: 8.5px 5px; font-size: 12.4px; font-weight: 900; cursor: pointer;
      display: inline-flex; align-items: center; justify-content: center; gap: 4px;
      transition: all .15s; white-space: nowrap;
    }
    .diag-studio-box {
      display: none;
      background: var(--bg-card-2); background-image: var(--card-sheen);
      border: 1.5px solid var(--border-strong); border-radius: 13px;
      padding: 11px 12px; margin-bottom: 9px;
      box-shadow: inset 0 1px 0 var(--bevel-top), 0 6px 20px rgba(0,0,0,0.28);
    }
    .diag-studio-box.show { display: block; }
    .dsb-hd { display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 7px; }
    .dsb-title { font-size: 13.6px; font-weight: 900; color: var(--gold); }
    .dsb-tip { font-size: 11px; color: var(--txt-3); }
    .dsb-input {
      width: 100%; padding: 11px 12px; border: 1.5px solid var(--border-strong); border-radius: 10px;
      font-size: 16px; line-height: 1.45; color: var(--input-txt); background: var(--input-bg);
      resize: none; margin-bottom: 8px;
      -webkit-user-select: text !important; user-select: text !important;
      pointer-events: auto !important; touch-action: manipulation; -webkit-appearance: none;
    }
    .dsb-input:focus { outline: none; border-color: var(--gold); box-shadow: 0 0 0 3px rgba(255,212,102,0.28); }
    .dsb-acts { display: flex; flex-wrap: wrap; gap: 7px; align-items: center; justify-content: space-between; }
    .dsb-acts-l, .dsb-acts-r { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
    .dsb-status { margin-top: 7px; font-size: 11.4px; font-weight: 800; color: var(--down); display: none; }
    .dsb-status.show { display: block; }
    .detail-nav-bar {
      display: none; grid-template-columns: 1fr auto 1fr; gap: 7px; align-items: center;
      background: var(--detail-card-2); border: 1px solid var(--border); border-radius: 10px;
      padding: 6px 8px; margin-bottom: 9px;
    }
    .detail-nav-bar.show { display: grid; }
    .dnav-btn {
      border: 1px solid var(--border); background: var(--detail-card); color: #ffffff;
      border-radius: 8px; padding: 6px 8px; font-size: 11.6px; font-weight: 800; cursor: pointer;
      white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
    }
    .dnav-btn:disabled { opacity: 0.36; cursor: not-allowed; }
    .dnav-mid { font-size: 11.4px; font-weight: 900; color: #ffe082; white-space: nowrap; text-align: center; padding: 0 4px; }
    tr.row-fresh td { box-shadow: inset 0 0 0 1px rgba(255,224,130,0.45); }
    .stk-card.row-fresh { border-color: var(--border-strong); }
    .room-tab .rcnt {
      padding: 1px 6px; border-radius: 999px; font-size: 10.4px; font-weight: 800;
      background: rgba(255,255,255,0.12); color: #e2e8f0;
    }
    .room-tab.active { background: var(--nav-active-bg); color: var(--nav-active-txt); box-shadow: var(--gold-glow); }
    .room-tab.active .rcnt { background: rgba(0,0,0,0.22); color: var(--nav-active-txt); }

    .guide-fold { background: var(--bg-card-2); border: 1px solid var(--border-subtle); border-radius: 10px; margin-bottom: 7px; overflow: hidden; }
    .guide-fold summary { list-style: none; padding: 6px 10px; font-size: 11.6px; font-weight: 800; color: var(--gold); cursor: pointer; display: flex; justify-content: space-between; align-items: center; }
    .guide-fold summary::-webkit-details-marker { display: none; }
    .guide-body { padding: 7px 10px; border-top: 1px dashed var(--border-subtle); font-size: 11.4px; line-height: 1.62; color: var(--txt-2); }

    .sub-tabs { display: flex; flex-wrap: wrap; align-items: center; gap: 5px; margin-bottom: 8px; }
    .stab {
      border: 1px solid var(--border-subtle); background: var(--bg-card-2); color: var(--txt-2);
      border-radius: 999px; padding: 4.5px 10px; font-size: 11.4px; font-weight: 800; cursor: pointer;
    }
    .stab.active { background: var(--gold-grad); color: var(--gold-text-on); border-color: transparent; box-shadow: var(--gold-glow); }
    .stab.sel-rj { background: rgba(220,38,38,0.18); color: var(--up); border-color: rgba(255,77,90,0.45); }
    .batch-del-inline {
      border: 1px solid var(--border-subtle); background: var(--bg-card-2); color: var(--txt-3);
      border-radius: 999px; padding: 4.5px 10px; font-size: 11.4px; font-weight: 800; cursor: pointer;
    }
    .batch-del-inline.has-sel { background: #dc2626; border-color: #dc2626; color: #fff; box-shadow: 0 2px 10px rgba(220,38,38,0.45); }

    .hub-sec-bar {
      display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 6px;
      padding: 7.5px 11px; background: var(--sec-gold-bg); color: var(--gold);
      border: 1px solid var(--border); border-bottom: none;
      border-radius: 11px 11px 0 0; font-size: 12.5px; font-weight: 900; margin-top: 7px;
      box-shadow: inset 0 1px 0 var(--bevel-top);
    }
    .hub-sec-bar.hold { background: var(--sec-hold-bg); color: #fff; }
    .hub-sec-bar.watch { background: var(--sec-watch-bg); color: var(--txt-2); cursor: pointer; }
    .hub-sec-bar.watch.folded { border-bottom: 1px solid var(--border); border-radius: 11px; margin-bottom: 2px; }
    .hub-sec-sub { font-size: 10.4px; font-weight: 600; opacity: 0.88; }
    .hold-empty-slim {
      background: var(--bg-card-2); border: 1px solid var(--border-subtle); border-left: 3.5px solid var(--gold);
      border-radius: 10px; padding: 7.5px 11px; margin: 2px 0 7px 0;
      font-size: 11.6px; color: var(--txt-2);
    }

    /* ===== 三星 Fold8 Ultra 展开态宽表 ===== */
    .hub-table-wrap, .table-box {
      border: 1px solid var(--border); border-radius: 0 0 11px 11px;
      overflow-x: auto; -webkit-overflow-scrolling: touch; margin-bottom: 6px; background: var(--row-bg);
    }
    .table-box { border-radius: 11px; }
    table { width: 100%; border-collapse: collapse; min-width: 660px; font-size: 12px; color: var(--txt-1); }
    th, td { padding: 9px 7px; text-align: center; border-bottom: 1px solid var(--border-subtle); vertical-align: middle; }
    th { background: var(--th-bg); font-weight: 800; color: var(--txt-3); white-space: nowrap; font-size: 11.2px; }
    td:first-child, th:first-child { text-align: left; min-width: 158px; max-width: 215px; }
    tr.row-buy td { background: var(--row-buy-bg); }
    tr.row-hold td { background: var(--row-hold-bg); }
    tr.row-warn td { background: var(--row-warn-bg); }
    tr.row-stop td { background: var(--row-stop-bg); }
    tr.row-wait td { background: var(--row-bg); }
    .stk-cell { display: flex; align-items: flex-start; gap: 7px; }
    .stk-chk { width: 15px; height: 15px; margin-top: 2px; accent-color: #f5c242; flex-shrink: 0; }
    .stk-info { cursor: pointer; min-width: 0; flex: 1; }
    .stk-r1 { display: flex; align-items: center; gap: 5px; }
    .sc-badge { display: inline-flex; align-items: center; justify-content: center; min-width: 26px; padding: 1.5px 5px; border-radius: 6px; font-size: 11px; font-weight: 900; background: var(--gold-grad); color: var(--gold-text-on); flex-shrink: 0; }
    .sc-badge.hi { background: linear-gradient(135deg, #22e58b, #15803d); color: #04180d; }
    .sc-badge.bad { background: var(--btn-muted-bg); color: var(--txt-3); }
    .sc-badge.diag { background: var(--bg-elev); color: var(--txt-2); border: 1px solid var(--border-subtle); }
    .sc-badge.obs { background: #1e293b; color: #93c5fd; }
    .sc-badge.pnl-up { background: #dc2626; color: #fff; }
    .sc-badge.pnl-dn { background: #16a34a; color: #fff; }
    .sc-badge.diag6-good { background: linear-gradient(135deg, #22e58b, #059669); color: #031a0f; border: 1px solid rgba(110,231,183,0.7); }
    .sc-badge.diag6-wait { background: var(--gold-grad); color: var(--gold-text-on); }
    .sc-badge.diag6-warn { background: linear-gradient(135deg, #f59e0b, #b45309); color: #fff; }
    .sc-badge.diag6-bad { background: linear-gradient(135deg, #ef4444, #991b1b); color: #fff; }
    .d6-card {
      background: var(--detail-card); border: 1.4px solid var(--border-strong); border-radius: 12px;
      padding: 10px 12px; margin-bottom: 10px; box-shadow: inset 0 1px 0 var(--bevel-top);
    }
    .d6-hd { display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 8px; }
    .d6-title { font-size: 13px; font-weight: 900; color: #ffe082; display: flex; align-items: center; gap: 6px; }
    .d6-tot { font-size: 12px; font-weight: 900; padding: 2px 9px; border-radius: 999px; background: var(--gold-grad); color: var(--gold-text-on); }
    .d6-tot.good { background: linear-gradient(135deg, #22e58b, #059669); color: #031a0f; }
    .d6-tot.bad { background: #dc2626; color: #fff; }
    .d6-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 7px 12px; }
    @media (max-width: 560px) { .d6-grid { grid-template-columns: 1fr; gap: 6px; } }
    .d6-row { background: var(--detail-card-2); border: 1px solid var(--border-subtle); border-radius: 8px; padding: 6px 8px; }
    .d6-top { display: flex; justify-content: space-between; align-items: center; font-size: 11.2px; font-weight: 800; color: #f8fafc; margin-bottom: 4px; }
    .d6-sc { color: #ffe082; font-variant-numeric: tabular-nums; }
    .d6-bar { height: 5px; border-radius: 999px; background: rgba(148,163,184,0.22); overflow: hidden; margin-bottom: 4px; }
    .d6-fill { height: 100%; border-radius: 999px; background: var(--gold-grad); }
    .d6-fill.hi { background: linear-gradient(90deg, #22e58b, #10b981); }
    .d6-fill.lo { background: linear-gradient(90deg, #ff4d5a, #dc2626); }
    .d6-tip { font-size: 10.4px; color: #cbd5e1; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .diag-hero-card {
      background: linear-gradient(150deg, rgba(255,212,102,0.16), var(--detail-card) 55%);
      border: 1.6px solid var(--border-strong); border-radius: 14px; padding: 12px 13px; margin-bottom: 10px;
      box-shadow: inset 0 1px 0 var(--bevel-top), 0 8px 24px rgba(0,0,0,0.35);
    }
    .dh-top { display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 8px; }
    .dh-tag { font-size: 11px; font-weight: 900; padding: 2px 9px; border-radius: 999px; background: var(--gold-grad); color: var(--gold-text-on); }
    .dh-score { font-size: 17px; font-weight: 900; color: #ffe082; font-variant-numeric: tabular-nums; }
    .dh-verdict { font-size: 14px; font-weight: 900; color: #ffffff; line-height: 1.45; margin-bottom: 6px; }
    .dh-summary { font-size: 12px; color: #e2e8f0; line-height: 1.58; }
    .dh-switch-note {
      margin-top: 8px; padding-top: 7px; border-top: 1px dashed var(--border-subtle);
      display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap;
      font-size: 11.2px; color: #cbd5e1;
    }
    .detail-sheet.is-diag-mode .view-switch { display: none; }
    .pdec-card {
      background: linear-gradient(155deg, rgba(255,212,102,0.14), var(--detail-card) 58%);
      border: 1.6px solid var(--border-strong); border-radius: 14px; padding: 12px 13px; margin-bottom: 10px;
      box-shadow: inset 0 1px 0 var(--bevel-top), 0 8px 26px rgba(0,0,0,0.40);
    }
    .pdec-card.buy { border-color: #22e58b; background: linear-gradient(150deg, rgba(16,185,129,0.22), var(--detail-card) 60%); }
    .pdec-card.warn { border-color: #f5c242; background: linear-gradient(150deg, rgba(217,119,6,0.20), var(--detail-card) 60%); }
    .pdec-card.stop { border-color: #ff4d5a; background: linear-gradient(150deg, rgba(220,38,38,0.25), var(--detail-card) 60%); }
    .pdec-hd { display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 9px; }
    .pdec-badge { font-size: 11px; font-weight: 900; padding: 2.5px 9px; border-radius: 999px; background: var(--gold-grad); color: var(--gold-text-on); }
    .pdec-hd-r { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
    .pdec-sc { font-size: 13px; font-weight: 900; color: #ffe082; font-variant-numeric: tabular-nums; }
    .pdec-acts-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 7px; margin-bottom: 8px; }
    @media (max-width: 580px) { .pdec-acts-grid { grid-template-columns: 1fr; gap: 6px; } }
    .pdec-act-box {
      background: rgba(6,9,16,0.72); border: 1px solid var(--border-subtle); border-radius: 10px; padding: 8px 10px;
    }
    .pdec-act-box.good { border-color: rgba(34,229,139,0.52); }
    .pdec-act-box.warn { border-color: rgba(245,194,66,0.52); }
    .pdec-act-box.stop { border-color: rgba(255,77,90,0.58); }
    .pdec-act-k { font-size: 10.6px; font-weight: 900; color: #94a3b8; margin-bottom: 3px; letter-spacing: 0.3px; }
    .pdec-act-v { font-size: 13px; font-weight: 900; color: #ffffff; line-height: 1.42; }
    .pdec-human {
      background: rgba(6,9,16,0.56); border: 1px solid var(--border-subtle); border-radius: 9px;
      padding: 8px 10px; font-size: 12.4px; line-height: 1.58; color: #f8fafc; margin-bottom: 7px;
    }
    .pdec-human b { color: #ffe082; }
    .pdec-red {
      background: rgba(220,38,38,0.22); border: 1px solid rgba(255,77,90,0.62); border-radius: 9px;
      padding: 7px 10px; font-size: 12px; font-weight: 800; color: #fecdd3; line-height: 1.5; margin-bottom: 7px;
    }
    .pdec-prices {
      font-size: 11.6px; font-weight: 800; color: #e2e8f0; background: var(--detail-card-2);
      border: 1px solid var(--border-subtle); border-radius: 8px; padding: 6.5px 9.5px; line-height: 1.5;
    }
    .pdec-prices b.bad { color: #ff6b7a; }
    .pdec-prices b.good { color: #34f59f; }
    .pdec-prices b.hi { color: #ffe082; }

    .brief-fold {
      background: var(--detail-card); border: 1px solid var(--border); border-radius: 11px;
      margin-bottom: 10px; overflow: hidden; box-shadow: inset 0 1px 0 rgba(255,255,255,0.08);
    }
    .brief-fold summary {
      list-style: none; padding: 9px 11px; cursor: pointer;
      display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap;
      font-size: 12.2px; font-weight: 800; color: #f8fafc; line-height: 1.48;
    }
    .brief-fold summary::-webkit-details-marker { display: none; }
    .bf-toggle {
      font-size: 10.8px; font-weight: 800; color: #ffe082; background: rgba(255,224,130,0.14);
      border: 1px solid rgba(255,224,130,0.40); border-radius: 999px; padding: 2px 9px; white-space: nowrap; flex-shrink: 0;
    }
    .bf-body { padding: 9px 10px 4px 10px; border-top: 1px dashed var(--border-subtle); }

    .ca-plain-list { display: flex; flex-direction: column; gap: 7px; justify-content: center; }
    .ca-plain-row {
      background: var(--detail-card-2); border: 1px solid var(--border-subtle); border-radius: 9px;
      padding: 8.5px 10px; font-size: 12.3px; line-height: 1.58; color: #f8fafc;
    }
    .ca-plain-row b.pl {
      display: inline-block; font-size: 11px; font-weight: 900; padding: 1px 7px; border-radius: 5px;
      margin-right: 6px; background: rgba(0,0,0,0.38); color: #ffe082;
    }
    .ca-plain-row b.pl.g { color: #34f59f; }
    .ca-plain-row b.pl.r { color: #ff6b7a; }
    .ca-raw-fold { margin-top: 6px; border: 1px dashed var(--border-subtle); border-radius: 8px; overflow: hidden; }
    .ca-raw-fold summary {
      list-style: none; padding: 6px 9px; font-size: 11px; font-weight: 800; color: #94a3b8; cursor: pointer;
      display: flex; justify-content: space-between; align-items: center;
    }
    .ca-raw-fold summary::-webkit-details-marker { display: none; }
    .ca-raw-body { padding: 6px 8px 8px 8px; border-top: 1px dashed var(--border-subtle); display: flex; flex-direction: column; gap: 5px; }
    .stk-name { font-size: 13.6px; font-weight: 800; color: var(--txt-1); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .stk-sub { font-size: 10.6px; color: var(--txt-3); margin-top: 2px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .stk-tags { display: flex; flex-wrap: wrap; gap: 3px; margin-top: 4px; }
    .chip { display: inline-block; padding: 1.5px 5.5px; border-radius: 5px; font-size: 10px; font-weight: 800; white-space: nowrap; }
    .chip.gold { background: rgba(255,212,102,0.18); color: var(--gold); border: 1px solid rgba(255,212,102,0.48); }
    .chip.dual { background: linear-gradient(135deg, #f59e0b, #ef233c); color: #fff; }
    .chip.blue { background: rgba(56,189,248,0.20); color: #7dd3fc; border: 1px solid rgba(125,211,252,0.45); }
    .chip.teal { background: rgba(20,184,166,0.22); color: #5eead4; border: 1px solid rgba(94,234,212,0.45); }
    .chip.green { background: rgba(34,229,139,0.18); color: #4ade80; border: 1px solid rgba(74,222,128,0.45); }
    .chip.red { background: rgba(255,77,90,0.20); color: #ff7b86; border: 1px solid rgba(255,123,134,0.45); }
    .chip.gray { background: var(--chip-gray-bg); color: var(--chip-gray-txt); border: 1px solid var(--chip-gray-bd); }
    html[data-theme="ivory_gold"] .chip.teal { color: #0f766e; }
    html[data-theme="ivory_gold"] .chip.blue { color: #1d4ed8; }
    html[data-theme="ivory_gold"] .chip.green { color: #15803d; }
    html[data-theme="ivory_gold"] .chip.red { color: #b91c1c; }
    .up { color: var(--up); font-weight: 800; }
    .down { color: var(--down); font-weight: 800; }
    .verdict-pill { display: inline-block; padding: 3.5px 8px; border-radius: 7px; font-size: 11.4px; font-weight: 800; margin-bottom: 3px; line-height: 1.35; }
    .verdict-pill.buy { background: #16a34a; color: #fff; }
    .verdict-pill.wait { background: rgba(59,130,246,0.20); color: #93c5fd; border: 1px solid rgba(147,197,253,0.42); }
    .verdict-pill.warn { background: rgba(245,158,11,0.20); color: #fde68a; border: 1px solid rgba(253,230,138,0.45); }
    .verdict-pill.stop { background: #dc2626; color: #fff; }
    .verdict-pill.hold { background: rgba(37,99,235,0.25); color: #bfdbfe; border: 1px solid rgba(147,197,253,0.48); }
    html[data-theme="ivory_gold"] .verdict-pill.wait { color: #1d4ed8; }
    html[data-theme="ivory_gold"] .verdict-pill.warn { color: #b45309; }
    html[data-theme="ivory_gold"] .verdict-pill.hold { color: #1e40af; }
    .pos-calc-line { font-size: 10.8px; color: var(--down); font-weight: 800; margin-top: 2px; }
    .lw-col { font-size: 11px; line-height: 1.45; text-align: left; display: inline-block; white-space: nowrap; color: var(--txt-2); }
    .lw-ts-pill { display: inline-block; font-size: 9.8px; font-weight: 700; padding: 1px 5px; border-radius: 4px; margin-top: 2px; background: rgba(20,184,166,0.20); color: #5eead4; border: 1px solid rgba(94,234,212,0.40); }
    .lw-ts-pill.stale { background: rgba(245,158,11,0.20); color: #fde68a; border-color: rgba(253,230,138,0.45); }
    .lw-ts-pill.miss { background: rgba(249,115,22,0.20); color: #fdba74; border-color: rgba(253,186,116,0.45); }
    html[data-theme="ivory_gold"] .lw-ts-pill { color: #0f766e; }
    html[data-theme="ivory_gold"] .lw-ts-pill.stale { color: #b45309; }
    html[data-theme="ivory_gold"] .lw-ts-pill.miss { color: #c2410c; }
    .act-td { width: 132px; min-width: 128px; }
    .act-grid { display: grid; grid-template-columns: repeat(2, minmax(56px, 1fr)); gap: 5px; justify-content: center; }
    .btn-mini {
      border: 1px solid transparent; border-radius: 7px; padding: 5.5px 6px; font-size: 11px; font-weight: 800;
      cursor: pointer; white-space: nowrap; text-align: center; line-height: 1.1;
    }
    .bm-chart { background: var(--gold-grad); color: var(--gold-text-on); box-shadow: inset 0 1px 0 rgba(255,255,255,0.5); }
    .bm-calc { background: #4f46e5; color: #fff; }
    .bm-hold { background: rgba(56,189,248,0.22); border-color: rgba(125,211,252,0.50); color: #bae6fd; }
    .bm-hold.on { background: #b45309; color: #fef08a; border-color: #f59e0b; }
    .bm-lw { background: rgba(20,184,166,0.22); border-color: rgba(94,234,212,0.48); color: #5eead4; }
    .bm-del { background: rgba(239,68,68,0.20); border-color: rgba(255,107,129,0.48); color: #ff8a98; }
    html[data-theme="ivory_gold"] .bm-hold { background: #0284c7; color: #fff; border-color: transparent; }
    html[data-theme="ivory_gold"] .bm-lw { background: #ccfbf1; color: #0f766e; }
    html[data-theme="ivory_gold"] .bm-del { background: #fee2e2; color: #b91c1c; }

    /* ===== 三星 Fold8 Ultra 外屏闭合态卡片流 ===== */
    .card-flow-wrap {
      display: flex; flex-direction: column; gap: 7px;
      padding: 8px; background: var(--bg-card-2); border: 1px solid var(--border); border-top: none;
      border-radius: 0 0 11px 11px; margin-bottom: 6px;
    }
    .card-flow-wrap.standalone { border-top: 1px solid var(--border); border-radius: 11px; }
    .stk-card {
      background: var(--bg-card); background-image: var(--card-sheen);
      border: 1px solid var(--border-subtle); border-radius: 12px; padding: 10px 11px;
      box-shadow: inset 0 1px 0 var(--bevel-top), 0 4px 12px rgba(0,0,0,0.24);
    }
    .stk-card.row-buy { border-left: 3.5px solid #22e58b; background: var(--row-buy-bg); }
    .stk-card.row-hold { border-left: 3.5px solid #38bdf8; background: var(--row-hold-bg); }
    .stk-card.row-warn { border-left: 3.5px solid #f59e0b; background: var(--row-warn-bg); }
    .stk-card.row-stop { border-left: 3.5px solid #ff4d5a; background: var(--row-stop-bg); }
    .sc-top { display: flex; justify-content: space-between; align-items: flex-start; gap: 8px; }
    .sc-px-box { text-align: right; flex-shrink: 0; }
    .sc-px { font-size: 16.5px; font-weight: 900; color: var(--txt-1); line-height: 1.15; }
    .sc-chg { font-size: 12px; margin-top: 2px; }
    .sc-mid { margin-top: 7px; padding-top: 6px; border-top: 1px dashed var(--border-subtle); cursor: pointer; }
    .sc-lw-row {
      margin-top: 6px; display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center;
      gap: 4px; font-size: 11px; color: var(--txt-2); background: var(--bg-card-2);
      padding: 5px 8px; border-radius: 7px; border: 1px solid var(--border-subtle);
    }
    .sc-acts { display: grid; grid-template-columns: repeat(4, 1fr); gap: 6px; margin-top: 8px; }
    .sc-acts .btn-mini { padding: 7px 4px; font-size: 11.3px; }

    /* ===== 皮肤选择器 & 更多网格抽屉 ===== */
    .more-drawer-bg { display: none; position: fixed; inset: 0; background: rgba(0,0,0,0.68); z-index: 240; }
    .more-drawer-bg.show { display: block; }
    .more-drawer {
      position: fixed; top: 56px; right: 12px; width: min(336px, calc(100vw - 24px));
      background: var(--modal-bg); border: 1px solid var(--modal-border); border-radius: 16px; padding: 12px;
      box-shadow: inset 0 1px 0 var(--bevel-top), 0 20px 50px rgba(0,0,0,0.62); z-index: 245; color: var(--txt-1);
    }
    .md-hd { display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px; padding-bottom: 7px; border-bottom: 1px solid var(--border-subtle); }
    .md-hd span { font-size: 13px; font-weight: 900; color: var(--gold); }
    .more-grid { display: grid; grid-template-columns: repeat(2, 1fr); gap: 8px; }
    .mg-item {
      border: 1px solid var(--border-subtle); background: var(--bg-card-2); color: var(--txt-1); border-radius: 11px;
      padding: 10px 8px; font-size: 12px; font-weight: 800; cursor: pointer; text-decoration: none;
      display: flex; align-items: center; gap: 6px;
    }
    .mg-item:active { border-color: var(--border-strong); color: var(--gold); }
    .skin-grid { display: grid; grid-template-columns: repeat(2, 1fr); gap: 8px; margin-top: 6px; }
    .skin-card {
      border: 1.5px solid var(--border-subtle); border-radius: 12px; padding: 10px; cursor: pointer;
      display: flex; flex-direction: column; gap: 5px; background: var(--bg-card-2); color: var(--txt-1);
      box-shadow: inset 0 1px 0 rgba(255,255,255,0.12);
    }
    .skin-card.active { border-color: var(--gold); box-shadow: 0 0 0 2px rgba(255,212,102,0.28), inset 0 1px 0 var(--bevel-top); }
    .skin-swatch { height: 24px; border-radius: 7px; display: flex; overflow: hidden; border: 1px solid rgba(255,255,255,0.22); }
    .skin-swatch i { flex: 1; display: block; }
    .skin-nm { font-size: 12.6px; font-weight: 900; }
    .skin-ds { font-size: 10.6px; color: var(--txt-3); line-height: 1.38; }

    /* ===== 个股详情页（100% 同步当前皮肤鎏金/绯红光泽质感，彻底消灭暗糟糟！） ===== */
    .detail-bg { display: none; position: fixed; inset: 0; background: rgba(4,6,12,0.94); z-index: 150; overflow-y: auto; -webkit-overflow-scrolling: touch; padding: 8px; }
    .detail-bg.show { display: block; }
    .detail-sheet {
      max-width: 980px; margin: 0 auto;
      background: var(--detail-bg-solid); background-image: var(--card-sheen); color: #f8fafc;
      border: 1.5px solid var(--border-strong); border-radius: 16px; padding: 13px;
      box-shadow: inset 0 1px 0 var(--bevel-top), 0 24px 60px rgba(0,0,0,0.78);
    }
    .ds-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 8px; padding-bottom: 9px; margin-bottom: 9px; border-bottom: 1px solid var(--border); }
    .ds-title { font-size: 17.5px; font-weight: 900; color: #ffffff; letter-spacing: 0.2px; }
    .ds-sub { font-size: 11.4px; color: #cbd5e1; margin-top: 3px; }
    .ds-fresh-bar { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 6px; }
    .ds-fpill { font-size: 10.4px; font-weight: 800; padding: 2px 8px; border-radius: 999px; background: var(--detail-card-2); color: #e2e8f0; border: 1px solid var(--border); }
    .ds-fpill.ok { color: #6ee7b7; border-color: rgba(34,229,139,0.52); background: rgba(16,185,129,0.18); }
    .ds-fpill.warn { color: #fde68a; border-color: rgba(250,204,21,0.55); background: rgba(217,119,6,0.22); }
    .ds-close { background: var(--detail-card-2); color: #fff; border: 1px solid var(--border-strong); border-radius: 9px; padding: 6px 12px; font-size: 12.5px; font-weight: 800; cursor: pointer; flex-shrink: 0; }
    .view-switch { display: grid; grid-template-columns: 1fr 1fr; gap: 6px; background: #080b13; padding: 4px; border-radius: 11px; border: 1px solid var(--border); margin-bottom: 10px; }
    .vs-btn { border: none; background: transparent; color: #cbd5e1; padding: 8.5px 6px; border-radius: 8px; font-size: 12.5px; font-weight: 900; cursor: pointer; }
    .vs-btn.active.s1 { background: linear-gradient(135deg, #fff2be 0%, #f5c242 52%, #c98a14 100%); color: #161003; box-shadow: 0 3px 14px rgba(245,194,66,0.36); }
    .vs-btn.active.s2 { background: linear-gradient(135deg, #5eead4 0%, #0d9488 52%, #0284c7 100%); color: #04191e; box-shadow: 0 3px 14px rgba(20,184,166,0.38); }
    .ds-act-bar { display: grid; grid-template-columns: repeat(5, 1fr); gap: 6px; margin-bottom: 10px; }
    @media (max-width: 540px) { .ds-act-bar { grid-template-columns: repeat(3, 1fr); } }
    .ds-btn {
      border: 1px solid var(--border); background: var(--detail-card-2); color: #ffffff;
      border-radius: 9px; padding: 7.5px 6px; font-size: 11.6px; font-weight: 800; cursor: pointer; text-align: center; white-space: nowrap;
      box-shadow: inset 0 1px 0 rgba(255,255,255,0.16);
    }
    .ds-btn.lw { background: var(--gold-grad); border-color: transparent; color: var(--gold-text-on); box-shadow: var(--gold-glow); }
    .ds-btn.hold { background: linear-gradient(135deg, #38bdf8, #2563eb); border-color: #93c5fd; color: #fff; }
    .ds-btn.shot { background: linear-gradient(135deg, #10b981, #0d9488); border-color: #5eead4; color: #fff; }
    .ds-btn.del { background: rgba(220,38,38,0.28); border-color: #ff5c6c; color: #ffd4d9; }

    .ruler-card { background: var(--detail-card); border: 1.2px solid var(--border); border-radius: 12px; padding: 10px 11px; margin-bottom: 10px; box-shadow: inset 0 1px 0 var(--bevel-top); }
    .ruler-hd { display: flex; justify-content: space-between; align-items: center; gap: 6px; flex-wrap: wrap; font-size: 12.5px; font-weight: 900; color: #ffe082; margin-bottom: 6px; }
    .ruler-stage { font-size: 11px; font-weight: 800; padding: 2px 8px; border-radius: 999px; background: var(--detail-card-2); color: #7dd3fc; border: 1px solid rgba(125,211,252,0.35); }
    .ruler-wrap { position: relative; padding: 22px 4px 6px 4px; }
    .ruler-track { position: relative; height: 10px; border-radius: 999px; background: #1e293b; }
    .ruler-seg { position: absolute; top: 0; height: 10px; }
    .ruler-dot { position: absolute; top: 50%; width: 15px; height: 15px; border-radius: 50%; background: #fff; border: 3px solid #ffd166; box-shadow: 0 0 12px rgba(255,209,102,0.95); transform: translate(-50%, -50%); z-index: 4; }
    .ruler-dot-lbl { position: absolute; top: -22px; transform: translateX(-50%); font-size: 10.6px; font-weight: 900; color: #161003; background: linear-gradient(135deg, #fff0b8, #f5c242); padding: 1px 6px; border-radius: 5px; white-space: nowrap; z-index: 5; }
    .ruler-items { display: grid; grid-template-columns: repeat(4, 1fr); gap: 6px; margin-top: 8px; }
    @media (max-width: 560px) { .ruler-items { grid-template-columns: repeat(2, 1fr); } }
    .ri-box { background: var(--detail-card-2); border: 1px solid var(--border-subtle); border-radius: 8px; padding: 6px 6px; text-align: center; }
    .ri-k { font-size: 10.4px; color: #cbd5e1; font-weight: 700; }
    .ri-v { font-size: 14px; font-weight: 900; margin: 2px 0 4px 0; }
    .ri-v.bad { color: #ff6b7a; } .ri-v.good { color: #34f59f; } .ri-v.hi { color: #7dd3fc; } .ri-v.warn { color: #ffe082; }
    .copy-px-btn { border: 1px solid var(--border); background: rgba(0,0,0,0.35); color: #f8fafc; border-radius: 5px; padding: 2px 8px; font-size: 10.2px; font-weight: 700; cursor: pointer; }

    .split-3-card { background: var(--detail-card); border: 1px solid var(--border); border-radius: 11px; padding: 9px 11px; margin-bottom: 10px; font-size: 12px; line-height: 1.6; color: #f1f5f9; }
    .s3-row { display: flex; align-items: baseline; gap: 6px; padding: 3.5px 0; border-bottom: 1px dashed var(--border-subtle); }
    .s3-row:last-child { border-bottom: none; }
    .s3-lbl { font-size: 10.8px; font-weight: 900; padding: 1.5px 6px; border-radius: 5px; background: var(--detail-card-2); color: #7dd3fc; white-space: nowrap; flex-shrink: 0; border: 1px solid rgba(125,211,252,0.3); }
    .s3-lbl.m { color: #ffe082; border-color: rgba(255,224,130,0.35); } .s3-lbl.s { color: #4ade80; border-color: rgba(74,222,128,0.35); }

    .diag-card { background: var(--detail-card); border: 1.6px solid var(--border-strong); border-radius: 13px; padding: 11px 12px; margin-bottom: 10px; box-shadow: inset 0 1px 0 var(--bevel-top); }
    .diag-card.buy { border-color: #22e58b; background: linear-gradient(145deg, rgba(16,185,129,0.22), var(--detail-card)); }
    .diag-card.warn { border-color: #f5c242; background: linear-gradient(145deg, rgba(217,119,6,0.22), var(--detail-card)); }
    .diag-card.stop { border-color: #ff4d5a; background: linear-gradient(145deg, rgba(220,38,38,0.26), var(--detail-card)); }
    .dc-hd { font-size: 15.2px; font-weight: 900; color: #ffffff; margin-bottom: 8px; line-height: 1.35; }
    .dc-line { background: rgba(7,10,18,0.68); border: 1px solid var(--border-subtle); border-radius: 8px; padding: 7.5px 9.5px; font-size: 12.4px; line-height: 1.58; color: #f8fafc; margin-bottom: 6px; }
    .dc-line:last-child { margin-bottom: 0; }
    .dc-tag { display: inline-block; font-size: 10.8px; font-weight: 900; padding: 1px 6px; border-radius: 4px; margin-right: 6px; background: var(--detail-card-2); color: #7dd3fc; }
    .dc-tag.m { color: #ffe082; } .dc-tag.a { color: #fb923c; }

    .intraday-box { background: #0c111c; border: 1.2px solid var(--border); border-radius: 11px; padding: 8px 9px; margin-bottom: 9px; cursor: pointer; box-shadow: inset 0 1px 0 var(--bevel-top); }
    .intraday-box:hover { border-color: var(--border-strong); }
    .c-intraday { height: 215px; width: 100%; pointer-events: none; }
    .top-ch-tabs { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; margin-bottom: 6px; }
    .tch-tab { border: 1px solid var(--border); background: var(--detail-card-2); color: #cbd5e1; border-radius: 7px; padding: 4px 10px; font-size: 11.4px; font-weight: 800; cursor: pointer; }
    .tch-tab.active { background: var(--gold-grad); color: var(--gold-text-on); border-color: transparent; box-shadow: var(--gold-glow); }
    .charts-2x2 { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; margin-bottom: 8px; }
    @media (max-width: 650px) { .charts-2x2 { grid-template-columns: 1fr; } }
    .pane-box { background: #0c111c; border: 1px solid var(--border); border-radius: 10px; padding: 6.5px 8px; cursor: pointer; min-width: 0; box-shadow: inset 0 1px 0 rgba(255,255,255,0.08); }
    .pane-box:hover { border-color: var(--border-strong); }
    .pane-hd { display: flex; justify-content: space-between; align-items: center; gap: 6px; margin-bottom: 3px; }
    .pane-t { font-size: 11.4px; font-weight: 800; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; flex: 1; }
    .pane-z { font-size: 10px; color: #ffe082; background: rgba(245,194,66,0.16); border: 1px solid rgba(255,224,130,0.42); border-radius: 4px; padding: 1px 5px; white-space: nowrap; }
    .pane-bot { font-size: 10.6px; color: #cbd5e1; margin-top: 3px; padding-top: 3px; border-top: 1px dashed #24324a; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .c-k { height: 188px; width: 100%; pointer-events: none; }
    .c-sub { height: 138px; width: 100%; pointer-events: none; }

    .chip-audit-card { background: var(--detail-card); border: 1.5px solid var(--border); border-radius: 12px; padding: 10px 11px; margin-bottom: 10px; box-shadow: inset 0 1px 0 var(--bevel-top); }
    .chip-audit-card.good { border-color: rgba(34,229,139,0.72); }
    .chip-audit-card.warn { border-color: rgba(245,194,66,0.72); }
    .chip-audit-card.bad { border-color: rgba(255,77,90,0.72); }
    .ca-head { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 6px; margin-bottom: 8px; }
    .ca-title { font-size: 13.2px; font-weight: 900; color: #ffe082; }
    .ca-badges { display: flex; flex-wrap: wrap; gap: 5px; align-items: center; }
    .ca-pill { font-size: 10.8px; font-weight: 800; padding: 2px 8px; border-radius: 999px; background: var(--detail-card-2); color: #f8fafc; border: 1px solid var(--border-subtle); }
    .ca-pill.good { background: rgba(16,185,129,0.25); color: #6ee7b7; border-color: #22e58b; }
    .ca-pill.warn { background: rgba(217,119,6,0.25); color: #fde68a; border-color: #f5c242; }
    .ca-pill.bad { background: rgba(220,38,38,0.28); color: #fda4af; border-color: #ff4d5a; }
    .ca-grid { display: grid; grid-template-columns: minmax(210px, 0.88fr) minmax(0, 1.32fr); gap: 9px; align-items: stretch; }
    @media (max-width: 660px) { .ca-grid { grid-template-columns: 1fr; } }
    .ca-chart-box { background: #0c111c; border: 1px solid var(--border); border-radius: 10px; padding: 6px 7px; cursor: pointer; display: flex; flex-direction: column; }
    .c-chip { width: 100%; height: 222px; flex: 1; pointer-events: none; }
    .ca-text-list { display: flex; flex-direction: column; gap: 6px; justify-content: space-between; }
    .ca-row { background: var(--detail-card-2); border: 1px solid var(--border-subtle); border-radius: 8px; padding: 7.5px 9.5px; font-size: 11.9px; line-height: 1.56; color: #f1f5f9; }
    .ca-row b.lbl { display: inline-block; font-size: 10.6px; padding: 1px 6px; border-radius: 4px; margin-right: 6px; background: rgba(0,0,0,0.35); color: #7dd3fc; }
    .ca-row b.lbl.p { color: #ffe082; } .ca-row b.lbl.e { color: #4ade80; } .ca-row b.lbl.z { color: #fb923c; }
    .layer-sec-lbl { font-size: 11.4px; font-weight: 900; color: #ffe082; margin: 4px 0 6px 2px; display: flex; justify-content: space-between; align-items: center; }

    .float-close { display: none; position: fixed; top: 50%; transform: translateY(-50%); z-index: 195; width: 28px; padding: 11px 3px; background: rgba(15,23,42,0.92); color: #ffe082; border: 1px solid var(--border-strong); font-size: 12px; font-weight: 900; cursor: pointer; flex-direction: column; align-items: center; gap: 3px; }
    .float-close span { font-size: 10px; writing-mode: vertical-rl; letter-spacing: 1px; }
    .float-close.left { left: 0; border-left: none; border-radius: 0 10px 10px 0; }
    .float-close.right { right: 0; border-right: none; border-radius: 10px 0 0 10px; }
    .detail-bg.show .float-close, .zoom-bg.show .float-close { display: flex; }

    .zoom-bg { display: none; position: fixed; inset: 0; background: rgba(2,6,14,0.97); z-index: 210; align-items: center; justify-content: center; padding: 10px; }
    .zoom-bg.show { display: flex; }
    .zoom-sheet { width: 100%; max-width: 1060px; background: #0b101b; border: 1.5px solid var(--border-strong); border-radius: 14px; padding: 10px 12px; }
    .c-zoom { width: 100%; height: min(64vh, 480px); min-height: 280px; }

    .shot-bg { display: none; position: fixed; inset: 0; background: rgba(2,6,14,0.95); z-index: 280; align-items: center; justify-content: center; padding: 12px; }
    .shot-bg.show { display: flex; }
    .shot-sheet { width: 100%; max-width: 540px; max-height: 90vh; display: flex; flex-direction: column; background: #0d1424; border: 1.5px solid #34d399; border-radius: 14px; padding: 12px; box-shadow: 0 24px 60px rgba(0,0,0,0.8); }
    .shot-tip { font-size: 12px; color: #86efac; font-weight: 800; margin-bottom: 8px; line-height: 1.45; }
    .shot-img-wrap { flex: 1; overflow-y: auto; -webkit-overflow-scrolling: touch; border: 1px solid #1e293b; border-radius: 10px; background: #090d16; padding: 4px; text-align: center; }
    .shot-img-wrap img { width: 100%; height: auto; border-radius: 8px; display: block; -webkit-touch-callout: default; user-select: auto; }
    .shot-wm { display: none; text-align: center; font-size: 10.5px; color: #94a3b8; padding-top: 8px; margin-top: 6px; border-top: 1px dashed #26344d; }
    .capturing-shot .shot-wm { display: block; }

    /* ===== 全主题弹窗（刻意移除 backdrop-filter，彻底杜绝安卓 WebView 输入法抢焦点卡顿！） ===== */
    .modal-bg { display: none; position: fixed; inset: 0; background: rgba(4,6,12,0.82); z-index: 300; align-items: flex-start; justify-content: center; padding: 18px 12px; overflow-y: auto; -webkit-overflow-scrolling: touch; }
    .modal-bg.show { display: flex; }
    .modal {
      background: var(--modal-bg); background-image: var(--card-sheen); color: var(--txt-1);
      border: 1.2px solid var(--modal-border); border-radius: 16px; padding: 16px; width: 100%; max-width: 500px;
      box-shadow: inset 0 1px 0 var(--bevel-top), 0 24px 56px rgba(0,0,0,0.62);
    }
    .modal.wide { max-width: 620px; }
    .modal-hd { display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 9px; }
    .modal-hd h3 { margin: 0; font-size: 16px; font-weight: 900; color: var(--gold); }
    .modal-x { border: 1px solid var(--border); background: var(--bg-card-2); color: var(--txt-1); border-radius: 8px; padding: 4px 10px; font-size: 13px; font-weight: 800; cursor: pointer; }
    .modal p { margin: 0 0 9px 0; font-size: 12px; color: var(--txt-3); line-height: 1.55; }
    .fld-lbl { display: block; font-size: 12px; font-weight: 800; color: var(--txt-2); margin-bottom: 4px; }
    .modal input[type="text"], .modal input[type="number"], .modal input[type="password"], .modal textarea, .modal select {
      width: 100%; padding: 11px 12px; border: 1.5px solid var(--border-strong); border-radius: 10px;
      font-size: 16px; margin-bottom: 10px; color: var(--input-txt); background: var(--input-bg);
      -webkit-user-select: text !important; user-select: text !important; pointer-events: auto !important; touch-action: manipulation; -webkit-appearance: none;
    }
    .modal input:focus, .modal textarea:focus { outline: none; border-color: var(--gold); box-shadow: 0 0 0 3px rgba(255,212,102,0.28); }
    .pill-btn { border: 1px solid var(--border); background: var(--bg-card-2); color: var(--txt-2); border-radius: 8px; padding: 5px 9px; font-size: 11.5px; font-weight: 700; cursor: pointer; }
    .mode-card-list { display: flex; flex-direction: column; gap: 8px; margin: 8px 0 10px 0; }
    .mode-card { border: 1.5px solid var(--border-subtle); background: var(--bg-card-2); border-radius: 12px; padding: 10px 12px; cursor: pointer; }
    .mode-card.active { border-color: var(--gold); background: var(--bg-elev); box-shadow: 0 2px 14px rgba(255,212,102,0.22); }
    .mc-hd { display: flex; justify-content: space-between; align-items: center; gap: 6px; margin-bottom: 4px; }
    .mc-title { font-size: 13.4px; font-weight: 900; color: var(--txt-1); }
    .mc-tag { font-size: 10.5px; font-weight: 800; padding: 2px 7px; border-radius: 999px; background: var(--btn-muted-bg); color: var(--txt-3); }
    .mode-card.active .mc-tag { background: var(--gold-grad); color: var(--gold-text-on); }
    .mc-money { font-size: 12px; font-weight: 800; color: var(--gold); margin-bottom: 3px; }
    .mc-desc { font-size: 11.4px; color: var(--txt-2); line-height: 1.52; }

    .news-list { display: flex; flex-direction: column; gap: 8px; max-height: 58vh; overflow-y: auto; -webkit-overflow-scrolling: touch; padding-right: 2px; }
    .news-item { border: 1px solid var(--border-subtle); border-radius: 11px; padding: 10px 11px; background: var(--bg-card-2); }
    .news-item.good { border-left: 4px solid #22e58b; }
    .news-item.bad { border-left: 4px solid #ff4d5a; }
    .news-item.mid { border-left: 4px solid var(--gold); }
    .ni-top { display: flex; justify-content: space-between; align-items: center; gap: 6px; margin-bottom: 5px; flex-wrap: wrap; }
    .ni-badge { font-size: 11px; font-weight: 900; padding: 2px 7px; border-radius: 6px; }
    .ni-badge.good { background: rgba(22,163,74,0.22); color: var(--down); }
    .ni-badge.bad { background: rgba(220,38,38,0.22); color: var(--up); }
    .ni-badge.mid { background: rgba(255,212,102,0.20); color: var(--gold); }
    .ni-time { font-size: 10.6px; color: var(--txt-3); font-weight: 700; }
    .ni-del { border: 1px solid var(--border); background: var(--bg-card); color: var(--txt-2); border-radius: 6px; padding: 2px 8px; font-size: 10.8px; font-weight: 800; cursor: pointer; }
    .ni-title { font-size: 12.6px; font-weight: 800; color: var(--txt-1); line-height: 1.48; margin-bottom: 4px; }
    .ni-rel { font-size: 11.4px; color: var(--txt-2); line-height: 1.48; }
    .ni-stk-link { display: inline-block; margin-top: 5px; margin-right: 5px; padding: 2px 8px; border-radius: 6px; background: var(--gold-grad); color: var(--gold-text-on); font-size: 11px; font-weight: 900; cursor: pointer; border: none; }

    .pending-calc-box { background: var(--detail-card); border: 1.5px dashed var(--border-strong); border-radius: 12px; padding: 12px; margin-bottom: 10px; text-align: center; }
    .pending-calc-box .pc-t { font-size: 13px; font-weight: 800; color: #ffe082; margin-bottom: 5px; }
    .pending-calc-box .pc-s { font-size: 11.6px; color: #e2e8f0; line-height: 1.55; margin-bottom: 9px; }
    .pending-calc-acts { display: flex; flex-wrap: wrap; justify-content: center; gap: 8px; }
    .modal-acts { display: flex; justify-content: flex-end; gap: 8px; flex-wrap: wrap; margin-top: 10px; }
    .btn { border: none; border-radius: 9px; padding: 8.5px 14px; font-size: 12.5px; font-weight: 900; cursor: pointer; }
    .btn-blue { background: var(--gold-grad); color: var(--gold-text-on); box-shadow: var(--gold-glow); }
    .btn-green { background: linear-gradient(135deg, #10b981, #059669); color: #fff; }
    .btn-amber { background: linear-gradient(135deg, #f59e0b, #d97706); color: #fff; }
    .btn-red { background: linear-gradient(135deg, #ef4444, #dc2626); color: #fff; }
    .btn-gray { background: var(--btn-muted-bg); color: var(--btn-muted-txt); }
    .sell-box { margin-top: 10px; padding: 10px; border-radius: 10px; background: rgba(217,119,6,0.14); border: 1.2px solid rgba(245,158,11,0.48); }
    .foot { margin-top: 12px; font-size: 10.8px; color: var(--txt-3); text-align: center; line-height: 1.5; }
  </style>
</head>
<body>
  <div id="toastBar" class="toast-bar">
    <span id="toastMsg">⏳ 处理中...</span>
    <div class="toast-acts">
      <button class="toast-retry" id="toastRetryBtn" onclick="execToastRetry()">🔄 重试</button>
      <button class="toast-x" onclick="hideToast()">✕</button>
    </div>
  </div>

  <div id="cloudProgPill" class="cloud-prog-pill">
    <span id="cloudProgTxt">☁️ 云端运行中...</span>
    <button class="toast-x" style="padding:1px 6px;font-size:10.5px;" onclick="hideCloudTracker()">✕</button>
  </div>

  <div class="wrap" id="mainHomeWrap">
    <!-- 第1层：极简奢华单行顶栏 -->
    <div class="top-header">
      <div class="th-left">
        <div class="th-title-row">
          <h1 class="th-title">🧭 双核驾驶舱</h1>
          <span class="stale-badge" id="staleBadge" onclick="syncRefreshAll()">🟡 数据偏旧·点刷新</span>
        </div>
        <div class="th-meta num" id="metaLine">上证 -- ｜ 云端 -- ｜ 现价 --</div>
      </div>
      <div class="th-right" data-html2canvas-ignore="true">
        <button class="top-chip skin-btn" id="btnSkinPick" onclick="openSkinModal()">🎨 黑金 ▾</button>
        <button class="top-chip" id="btnTopNews" onclick="openNewsModal()">
          <span>📰 题材</span><span class="news-dot" id="newsUnreadDot">0</span>
        </button>
        <button class="top-chip live-on" id="livePill" onclick="toggleAutoLive()">🟢 15秒</button>
        <button class="top-chip more-btn" onclick="openMoreDrawer()">⚙️ 更多 ▾</button>
      </div>
    </div>

    <!-- 第2层：顶部精密 4 键指令条（选股最前 · 一键更新 · 加自选 · 同步刷新最后） -->
    <div class="cmd-strip" data-html2canvas-ignore="true">
      <button class="cmd-btn accent" id="btnScreen" onclick="openScreenModal()">
        <div class="cmd-l"><span class="cmd-ico">🎯</span><div class="cmd-txt"><div class="cmd-lbl">双系统选股</div><div class="cmd-sub" id="tsBtnScreen">上次 --</div></div></div>
      </button>
      <button class="cmd-btn" id="btnSmartLw" onclick="openQuickUpdateModal()">
        <div class="cmd-l"><span class="cmd-ico">⚡</span><div class="cmd-txt"><div class="cmd-lbl">一键更新</div><div class="cmd-sub" id="tsBtnLw">未验 --</div></div></div>
      </button>
      <button class="cmd-btn" onclick="goToDiagStudio()">
        <div class="cmd-l"><span class="cmd-ico">🩺</span><div class="cmd-txt"><div class="cmd-lbl">一键诊股</div><div class="cmd-sub">独立工作台</div></div></div>
      </button>
      <button class="cmd-btn" id="btnSyncRefresh" onclick="syncRefreshAll()">
        <div class="cmd-l"><span class="cmd-ico">🔄</span><div class="cmd-txt"><div class="cmd-lbl">同步刷新</div><div class="cmd-sub" id="tsBtnSync">现价 --</div></div></div>
      </button>
    </div>

    <!-- 第3层：资产 + 动态模式 + 双总闸 精致合体卡 -->
    <div id="topCockpitWrap"></div>

    <!-- 第4层：「📋 今日实盘作战清单」直显专栏（直接上屏，无需按钮） -->
    <div id="dailyBriefWrap" class="brief-panel"></div>

    <!-- 重点交易异动雷达 & 题材关联新闻速报条 -->
    <div id="radarStrip" class="radar-strip"></div>
    <div id="newsBar" class="news-bar" onclick="openNewsModal()"></div>

    <!-- 第5层：实盘选股面板（实战总台/四核波段/首板与起爆 直接紧贴下方股票列表，键程最短！） -->
    <div class="board-shell">
      <div class="room-nav">
        <button class="room-tab r-hold" id="roomHoldBtn" onclick="switchRoom('hold')">🧭 实战总台<span class="rcnt" id="cntRoomHold">0</span></button>
        <button class="room-tab r-s1" id="roomS1Btn" onclick="switchRoom('sys1')">🏆 四核波段<span class="rcnt" id="cntRoomS1">0</span></button>
        <button class="room-tab r-s2" id="roomS2Btn" onclick="switchRoom('sys2')">🔷 首板与起爆<span class="rcnt" id="cntRoomS2">0</span></button>
        <button class="room-tab r-diag" id="roomDiagBtn" onclick="switchRoom('diag')">🩺 一键诊股<span class="rcnt" id="cntRoomDiag">0</span></button>
      </div>

      <div id="diagStudioBox" class="diag-studio-box" data-html2canvas-ignore="true">
        <div class="dsb-hd">
          <div class="dsb-title">🩺 一键诊股独立工作台 · 多股并发 1 秒出红黑榜</div>
          <div class="dsb-tip">单股直开详情 · 多股同屏按诊分排榜</div>
        </div>
        <textarea id="diagSearchInput" class="dsb-input" rows="2" inputmode="text" autocomplete="off" autocorrect="off" autocapitalize="off" spellcheck="false" placeholder="点此直接输沪深主板股票名称或6位代码（空格或逗号隔开，例如：华润三九 600519 中国长城 003040）"></textarea>
        <div class="dsb-acts">
          <div class="dsb-acts-l">
            <button type="button" class="btn btn-blue" id="btnRunDiagStudio" onclick="submitDiagStudio()">🚀 立即诊股</button>
            <button type="button" class="btn btn-gray" onclick="clearDiagSearchInput()">🧹 清空输入</button>
          </div>
          <div class="dsb-acts-r">
            <button type="button" class="btn btn-green" onclick="goFetchDiagLaowang()">⚡ 仅验诊股区老王</button>
            <button type="button" class="btn btn-amber" onclick="openClearAllDiagModal()">🗑️ 清空已看诊股</button>
          </div>
        </div>
        <div id="diagStudioStatus" class="dsb-status"></div>
      </div>

      <div id="roomSubWrap"></div>
      <div id="hubSectionsWrap"></div>
      <div id="singleTableWrap"></div>
    </div>

    <div class="foot">
      双系统插件化独立运行：🏆四核波段 与 🔷首板与起爆 100% 物理隔离；自动选股严禁自动删票，确认卖出平仓自动彻底移出。
    </div>
  </div>

  <!-- 右上角「⚙️ 更多」2列网格工具抽屉 -->
  <div class="more-drawer-bg" id="moreDrawerBg" onclick="closeMoreDrawer()">
    <div class="more-drawer" onclick="event.stopPropagation()">
      <div class="md-hd">
        <span>🛠️ 驾驶舱工具与设置</span>
        <button class="modal-x" onclick="closeMoreDrawer()">✕</button>
      </div>
      <div class="more-grid">
        <button class="mg-item" onclick="closeMoreDrawer();openSkinModal()">🎨 切换高定皮肤</button>
        <button class="mg-item" onclick="closeMoreDrawer();openAlarmHealthModal()">🔔 闹钟体检</button>
        <a class="mg-item" href="./forward.html" onclick="closeMoreDrawer()">📊 前向分账</a>
        <button class="mg-item" id="btnHomeShot" onclick="closeMoreDrawer();captureHomeScreenshot()">📸 整页截图</button>
        <button class="mg-item" id="btnBind" onclick="closeMoreDrawer();openPatModal()">⚙️ 绑定遥控器</button>
        <button class="mg-item" onclick="closeMoreDrawer();triggerCloudWatch('watch_only')">☁️ 云端重算</button>
        <button class="mg-item" onclick="closeMoreDrawer();openModal('importModal')">📋 手贴老王</button>
        <button class="mg-item" onclick="closeMoreDrawer();location.reload()">🔄 强刷整页</button>
      </div>
    </div>
  </div>

  <!-- 高定皮肤切换弹窗（4套奢华主题一键秒切） -->
  <div class="modal-bg" id="skinModal" onclick="if(event.target===this) closeModal('skinModal')">
    <div class="modal" onclick="event.stopPropagation()">
      <div class="modal-hd">
        <h3>🎨 选择 5 套高定镜面皮肤（首页＋详情页同步换肤）</h3>
        <button class="modal-x" onclick="closeModal('skinModal')">✕</button>
      </div>
      <p>实时全站换肤并自动记忆在本机（三星 Fold8 Ultra 外屏与展开内屏同步生效）。</p>
      <div id="skinGridWrap" class="skin-grid"></div>
      <div class="modal-acts">
        <button class="btn btn-gray" onclick="closeModal('skinModal')">完成</button>
      </div>
    </div>
  </div>

  <!-- 详情页 -->
  <div class="detail-bg" id="detailModal" onclick="if(event.target===this) closeDetailModal()">
    <button class="float-close left" data-html2canvas-ignore="true" onclick="event.stopPropagation();closeDetailModal()">✕<span>关闭</span></button>
    <button class="float-close right" data-html2canvas-ignore="true" onclick="event.stopPropagation();closeDetailModal()">✕<span>关闭</span></button>
    <div class="detail-sheet" id="detailSheet"></div>
  </div>

  <!-- 全屏放大图 -->
  <div class="zoom-bg" id="zoomModal" onclick="if(event.target===this) closeZoomModal()">
    <button class="float-close left" data-html2canvas-ignore="true" onclick="event.stopPropagation();closeZoomModal()">✕<span>退出</span></button>
    <button class="float-close right" data-html2canvas-ignore="true" onclick="event.stopPropagation();closeZoomModal()">✕<span>退出</span></button>
    <div class="zoom-sheet" id="zoomSheet" onclick="event.stopPropagation()">
      <div class="ds-head" style="margin-bottom:6px;padding-bottom:6px;">
        <div class="ds-title" id="zoomTitle" style="font-size:14.5px;color:#facc15;">📊 图表放大</div>
        <div style="display:flex;gap:6px;align-items:center;" data-html2canvas-ignore="true">
          <button class="btn btn-green" id="btnZoomShot" style="padding:5px 10px;font-size:12px;" onclick="captureZoomScreenshot()">📸 截图</button>
          <button class="ds-close" onclick="closeZoomModal()">退出 ✕</button>
        </div>
      </div>
      <div id="zoomSub" style="font-size:11.5px;color:#cbd5e1;margin-bottom:6px;"></div>
      <div id="chZoom" class="c-zoom"></div>
      <div id="zoomBot" style="font-size:11.2px;color:#38bdf8;margin-top:6px;"></div>
    </div>
  </div>

  <!-- 一键更新弹窗 -->
  <div class="modal-bg" id="quickUpdateModal" onclick="if(event.target===this) closeModal('quickUpdateModal')">
    <div class="modal" onclick="event.stopPropagation()">
      <div class="modal-hd">
        <h3>⚡ 一键更新（老王暗盘 ＋ 云端按需联动）</h3>
        <button class="modal-x" onclick="closeModal('quickUpdateModal')">✕</button>
      </div>
      <p id="quStatusDesc">平时选股时云端已算好全部指标图，只需 3 秒抓一次老王明暗盘即可同步重算分数与风控结论。</p>
      <div style="display:flex;flex-direction:column;gap:8px;margin:10px 0;">
        <button class="btn btn-green" style="padding:11px;text-align:left;" onclick="runOneTapComboUpdate(false)">
          ⚡ 极速验老王（全盘 · 约3~5秒）<br>
          <span style="font-size:11px;font-weight:600;opacity:0.92;">3~5秒抓回全池明暗盘立刻重算分数与风控，绝不触发慢速云端等待</span>
        </button>
        <button class="btn btn-blue" style="padding:11px;text-align:left;" onclick="runOneTapComboUpdate(true)">
          🚀 一条龙全跑：验老王 → 自动触发云端全池重算<br>
          <span style="font-size:11px;font-weight:600;opacity:0.92;">先抓完老王带回，回驾驶舱后自动启动云端重算并实时追踪进度条</span>
        </button>
      </div>
      <div class="modal-acts">
        <button class="btn btn-gray" onclick="closeModal('quickUpdateModal')">取消</button>
      </div>
    </div>
  </div>

  <!-- 题材关联新闻电报中心 -->
  <div class="modal-bg" id="newsModal" onclick="if(event.target===this) closeModal('newsModal')">
    <div class="modal wide" onclick="event.stopPropagation()">
      <div class="modal-hd">
        <h3>📰 题材关联电报中心（自动滤噪 · 阅后即删）</h3>
        <button class="modal-x" onclick="closeModal('newsModal')">✕</button>
      </div>
      <p>仅展示与你当前<b>持仓/精选/自选股票及所属题材</b>直接关联，或影响全盘的<b>重大宏观利好/黑天鹅</b>；无关杂讯已自动过滤，超过24小时自动过期清理。</p>
      <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;flex-wrap:wrap;margin-bottom:9px;">
        <div style="display:flex;gap:5px;flex-wrap:wrap;" id="newsFilterTabs">
          <button class="stab active" id="nfAll" onclick="setNewsFilter('all')">全部相关</button>
          <button class="stab" id="nfBad" onclick="setNewsFilter('bad')">🔴 利空/避险</button>
          <button class="stab" id="nfGood" onclick="setNewsFilter('good')">🟢 利好/催化</button>
        </div>
        <div style="display:flex;gap:5px;">
          <button class="pill-btn" onclick="loadNewsRadar(true)">🔄 刷最新</button>
          <button class="pill-btn" style="color:var(--up);border-color:rgba(239,68,68,0.45);" onclick="clearAllReadNews()">🧹 全部阅毕清空</button>
        </div>
      </div>
      <div id="newsListWrap" class="news-list"></div>
    </div>
  </div>

  <!-- 持仓买入/卖出平仓 -->
  <div class="modal-bg" id="holdModal" onclick="if(event.target===this) closeModal('holdModal')">
    <div class="modal" onclick="event.stopPropagation()">
      <div class="modal-hd">
        <h3 id="holdModalTitle">💼 买入持仓 / 卖出平仓</h3>
        <button class="modal-x" onclick="closeModal('holdModal')">✕</button>
      </div>
      <p>买入即锁定所属策略的专属退出规则（绝不互相误杀）；点下方「确认卖出并移出」会记入实盘交割账本，并<b>同步从关注池彻底删除，刷新永不再出现</b>。</p>
      <label class="fld-lbl">1. 买入所属规则轨道（决定闹钟怎么守护它）</label>
      <select id="holdTrackSelect">
        <option value="sys1_quad">🏆 四核波段（-4.5%硬损 / 次日跌超-2%压均价速砍 / +3%卖半 / 5天）</option>
        <option value="sys2_f05">🐉 游龙·锁筹真龙首板（-5.2%硬线 / +4.5%锁+3%利润垫 / 2天快周转）</option>
        <option value="sys2_f01">🌋 火山·底部蓄势起爆（-6.5%硬线 / 盈超+5%破10日均线离场 / 20天）</option>
      </select>
      <label class="fld-lbl">2. 买入成本价（元）*</label>
      <input id="holdCostInput" type="number" step="0.001" placeholder="例如：10.25" oninput="updateSellPreview()">
      <label class="fld-lbl">3. 已先卖半价（选填，留空表示满仓未卖半）</label>
      <input id="holdHalfInput" type="number" step="0.001" placeholder="若冲+3%已先卖一半，填入成交价">
      <label class="fld-lbl">4. 买入后最高价（选填，留空自动按成本和现价较大值）</label>
      <input id="holdPeakInput" type="number" step="0.001" placeholder="留空自动计算">
      <div class="modal-acts" style="margin-top:4px;">
        <button class="btn btn-gray" onclick="closeModal('holdModal')">取消</button>
        <button class="btn btn-blue" onclick="saveHolding()">💾 保存买入持仓</button>
      </div>
      <div class="sell-box">
        <div style="font-size:13px;font-weight:800;color:var(--gold);margin-bottom:6px;">💰 卖出平仓（记入实盘账本 + 从列表彻底移出）</div>
        <label class="fld-lbl">卖出成交价（元）</label>
        <input id="holdSellPxInput" type="number" step="0.001" placeholder="输入实际卖出价" oninput="updateSellPreview()">
        <label class="fld-lbl">卖出备注（选填）</label>
        <input id="holdSellNoteInput" type="text" placeholder="例如：+3%卖半 / 次日速砍 / 破10日均线止盈">
        <div id="sellPrevTxt" style="font-size:12px;font-weight:700;color:var(--txt-2);margin-bottom:8px;">填入买卖价后自动试算净盈亏（扣0.20%费用）</div>
        <div class="modal-acts" style="justify-content:space-between;margin-top:4px;">
          <button class="btn btn-gray" style="font-size:11.5px;color:var(--up);" onclick="clearHoldingMistake()">仅清除误录(留自选)</button>
          <button class="btn btn-amber" onclick="confirmSellAndRemove()">✅ 确认卖出并彻底移出</button>
        </div>
      </div>
    </div>
  </div>

  <!-- 动态本金 + 3张智能模式说明卡 -->
  <div class="modal-bg" id="capModal" onclick="if(event.target===this) closeModal('capModal')">
    <div class="modal wide" onclick="event.stopPropagation()">
      <div class="modal-hd">
        <h3>💰 总本金与买卖仓位模式（按本金实时算操作）</h3>
        <button class="modal-x" onclick="closeModal('capModal')">✕</button>
      </div>
      <label class="fld-lbl">1. 你的总可用本金（元）— 修改数字下方操作金额立刻联动更新</label>
      <input id="capInput" type="number" step="1000" min="5000" placeholder="例如：100000" oninput="renderModeCardsLive()">
      <div style="display:flex;flex-wrap:wrap;gap:6px;margin:-4px 0 10px 0;">
        <button class="pill-btn" onclick="setCapQuick(50000)">5万</button>
        <button class="pill-btn" onclick="setCapQuick(100000)">10万</button>
        <button class="pill-btn" onclick="setCapQuick(200000)">20万</button>
        <button class="pill-btn" onclick="setCapQuick(500000)">50万</button>
        <button class="pill-btn" onclick="setCapQuick(1000000)">100万</button>
      </div>
      <label class="fld-lbl">2. 点击选择四核波段买卖模式（实时查看每种模式怎么买、怎么卖）</label>
      <div id="modeCardsWrap" class="mode-card-list"></div>
      <div class="modal-acts">
        <button class="btn btn-gray" onclick="closeModal('capModal')">取消</button>
        <button class="btn btn-blue" onclick="saveCapitalModal()">💾 保存并重算全盘股数</button>
      </div>
    </div>
  </div>

  <!-- 启动双系统云端选股 -->
  <div class="modal-bg" id="screenModal" onclick="if(event.target===this) closeModal('screenModal')">
    <div class="modal" onclick="event.stopPropagation()">
      <div class="modal-hd">
        <h3>🎯 启动双系统云端同步选股</h3>
        <button class="modal-x" onclick="closeModal('screenModal')">✕</button>
      </div>
      <p>一次拉取全主板免费数据，后台同步独立运行两套策略（选出即带全套4联图与筹码峰，绝不自动删旧票）。</p>
      <label style="display:flex;align-items:center;gap:8px;padding:7px 0;font-size:13px;"><input type="checkbox" id="chkRunS1" checked> <b>🏆 运行四核波段选股</b>（皇冠/火焰/火箭/水滴）</label>
      <label style="display:flex;align-items:center;gap:8px;padding:7px 0;font-size:13px;"><input type="checkbox" id="chkRunS2" checked> <b>🔷 运行首板与起爆选股</b>（锁筹真龙首板 + 底部蓄势起爆）</label>
      <label style="display:flex;align-items:center;gap:8px;padding:7px 0;font-size:12.5px;color:#f59e0b;"><input type="checkbox" id="chkClearOld"> 选股前清空旧自动选股（默认不勾，严禁自动删票）</label>
      <div class="modal-acts">
        <button class="btn btn-gray" onclick="closeModal('screenModal')">取消</button>
        <button class="btn btn-blue" onclick="submitDualScreen()">🚀 立即同步选股</button>
      </div>
    </div>
  </div>

  <!-- 手动粘贴老王 -->
  <div class="modal-bg" id="importModal" onclick="if(event.target===this) closeModal('importModal')">
    <div class="modal" onclick="event.stopPropagation()">
      <div class="modal-hd">
        <h3>📋 手动粘贴老王明暗盘数据</h3>
        <button class="modal-x" onclick="closeModal('importModal')">✕</button>
      </div>
      <p>每行格式：<code>代码,明盘,暗盘</code>（例如 <code>605066,-175.06万,-824.19万</code>），填入后自动追加到当日分钟轨迹并实时重算三层透视与一票否决结论。</p>
      <textarea id="importText" rows="5" placeholder="605066,-175.06万,-824.19万"></textarea>
      <div class="modal-acts">
        <button class="btn btn-gray" onclick="closeModal('importModal')">取消</button>
        <button class="btn btn-green" onclick="applyManualLaowang()">✅ 立即导入并重算</button>
      </div>
    </div>
  </div>

  <!-- 删除确认 -->
  <div class="modal-bg" id="deleteModal" onclick="if(event.target===this) closeModal('deleteModal')">
    <div class="modal" onclick="event.stopPropagation()">
      <div class="modal-hd">
        <h3>🗑️ 确认移出清单</h3>
        <button class="modal-x" onclick="closeModal('deleteModal')">✕</button>
      </div>
      <p id="delConfirmText">确定手动移出选中的股票吗？</p>
      <div class="modal-acts">
        <button class="btn btn-gray" onclick="closeModal('deleteModal')">取消</button>
        <button class="btn btn-red" id="btnConfirmDel" onclick="executeDelete()">确认移出</button>
      </div>
    </div>
  </div>

  <!-- 闹钟体检 -->
  <div class="modal-bg" id="alarmModal" onclick="if(event.target===this) closeModal('alarmModal')">
    <div class="modal" onclick="event.stopPropagation()">
      <div class="modal-hd">
        <h3>🔔 手机实时闹钟体检与一键测铃</h3>
        <button class="modal-x" onclick="closeModal('alarmModal')">✕</button>
      </div>
      <div id="alarmHealthBody" style="font-size:12.4px;line-height:1.65;color:var(--txt-2);margin-bottom:10px;">⏳ 正在读取手机闹钟状态...</div>
      <div class="modal-acts" style="justify-content:space-between;">
        <button class="btn btn-amber" id="btnBatteryOpt" onclick="openAppBatterySettings()">🔋 去开防杀后台</button>
        <div style="display:flex;gap:6px;">
          <button class="btn btn-green" onclick="runAppTestNotification()">🔔 立即测铃(含3秒锁屏)</button>
          <button class="btn btn-gray" onclick="closeModal('alarmModal')">关闭</button>
        </div>
      </div>
    </div>
  </div>

  <!-- 绑定 GitHub 遥控钥匙 -->
  <div class="modal-bg" id="patModal" onclick="if(event.target===this) closeModal('patModal')">
    <div class="modal" onclick="event.stopPropagation()">
      <div class="modal-hd">
        <h3>⚙️ 绑定 GitHub 遥控钥匙</h3>
        <button class="modal-x" onclick="closeModal('patModal')">✕</button>
      </div>
      <p>粘贴你的个人钥匙（<code>ghp_</code> 开头，勾选 repo 与 workflow），仅保存在本机浏览器，用于手机一键记持仓、确认卖出移出、删票、实时追踪云端计算进度和远程启动选股。</p>
      <input id="patInput" type="password" placeholder="粘贴 ghp_ 开头的钥匙...">
      <div class="modal-acts">
        <button class="btn btn-gray" onclick="clearPat()">清除</button>
        <button class="btn btn-blue" onclick="savePat()">💾 保存钥匙</button>
      </div>
    </div>
  </div>

  <!-- 截长图预览 -->
  <div class="shot-bg" id="shotModal" onclick="if(event.target===this) closeShotModal()">
    <div class="shot-sheet" onclick="event.stopPropagation()">
      <div class="shot-tip">✅ 高清长图已生成！已尝试自动下载，也可<b>长按下方图片 → 保存到相册 / 转发</b></div>
      <div class="shot-img-wrap"><img id="shotPreviewImg" src="" alt="高清长图预览"></div>
      <div class="modal-acts" style="margin-top:9px;">
        <a class="btn btn-green" id="shotDownloadLink" href="#" download="stock_diag.png" style="text-decoration:none;">💾 再次保存图片</a>
        <button class="btn btn-gray" onclick="closeShotModal()">关闭 ✕</button>
      </div>
    </div>
  </div>
<script>
let REPO = "__REPO_FULL_NAME__";
if (!REPO || REPO.indexOf("/") === -1) {
  const hp = location.hostname.split(".");
  const pp = location.pathname.split("/").filter(Boolean);
  if (hp.length >= 3 && hp[1] === "github" && pp.length >= 1) REPO = hp[0] + "/" + pp[0];
}
let STATE = __INITIAL_DATA_JSON__;
let CHARTS_MAP = {};
let CHARTS_LOADED = false;
let INTRADAY_CACHE = {};
let MULTIDAY_CACHE = {};
let OPEN_TOP_TAB = "fs";
let H2C_PROMISE = null;

const KEY_PAT = "DWL_GH_PAT";
const KEY_CAP = "DWL_V193_CAP";
const KEY_RISK = "DWL_V193_RISK";
const KEY_SKIN = "DWL_V197_SKIN";
const KEY_LW = "DWL_V193_LW_CACHE";
const KEY_LW_PTS = "DWL_V193_LW_INTRADAY";
const KEY_HOLD = "DWL_V193_HOLD_CACHE";
const KEY_SOLD_TOMBSTONE = "DWL_V193_SOLD_TOMB";
const KEY_RETURN_CODE = "DWL_RETURN_MODAL_V1";
const KEY_LOCAL_WATCH = "DWL_V194_LOCAL_WATCH";
const KEY_KLINE_CACHE = "DWL_V195_KLINE_HIST";
const KEY_DISMISSED_NEWS = "DWL_V196_NEWS_DISMISSED";
const KEY_CHAIN_CLOUD = "DWL_V196_CHAIN_CLOUD";
let KLINE_MEM = {};
let LAST_CLOUD_TECH_TS = String((STATE && (STATE.tech_ts || STATE.update_time)) || "");

const LUX_SKINS = [
  { key: "obsidian_gold", shortName: "黑金", title: "🖤 黑金尊享", desc: "曜石黑底 × 24K液态鎏金高光，黑卡私人银行旗舰（默认）", colors: ["#07080d", "#171d2e", "#fff2be", "#f5c242"] },
  { key: "crimson_black", shortName: "红黑", title: "❤️‍🔥 绯红黑曜", desc: "超跑级红黑高定 × 宝石绯红金属光泽 × 香槟金细边", colors: ["#090507", "#2b1620", "#ff4d63", "#ffd97d"] },
  { key: "sapphire_plat", shortName: "蓝金", title: "🌌 蓝金私行", desc: "皇室蓝宝石 × 冰钻铂金高光，华尔街量化对冲终端", colors: ["#050b18", "#132340", "#bae6fd", "#38bdf8"] },
  { key: "emerald_jade", shortName: "墨玉", title: "💚 墨玉鎏金", desc: "帝王祖母绿墨玉 × 24K金箔高光，国风老钱奢华", colors: ["#04100c", "#102e24", "#ffe082", "#10b981"] },
  { key: "ivory_gold", shortName: "象牙", title: "🤍 象牙鎏金", desc: "丝缎珍珠象牙白 × 镜面拉丝鎏金，白天户外强光护眼", colors: ["#f5f0e4", "#fffefb", "#ebb942", "#1b1711"] },
];
let ACTIVE_SKIN = localStorage.getItem(KEY_SKIN) || "obsidian_gold";
if (!LUX_SKINS.some(s => s.key === ACTIVE_SKIN)) ACTIVE_SKIN = "obsidian_gold";
document.documentElement.setAttribute("data-theme", ACTIVE_SKIN);

let USER_CAPITAL = Math.max(5000, Number(localStorage.getItem(KEY_CAP) || 100000));
let RISK_MODE = localStorage.getItem(KEY_RISK) || (STATE && STATE.default_risk_mode) || "conservative";
let DRAFT_RISK_MODE = RISK_MODE;
let ACTIVE_ROOM = "hold";
let SUB_FILTER = { hold: "all", sys1: "all", sys2: "all", diag: "all" };
let DIAG_RECENT_SET = new Set();
let DETAIL_NAV_CODES = [];
let HUB_WATCH_OPEN = true;
let BRIEF_OPEN = true;
let CHIP_INST = null;
let SELECTED_CODES = new Set();
let PENDING_DEL_CODES = [];
let EDIT_HOLD_CODE = "";
let OPEN_CODE = "";
let OPEN_VIEW_SYS = "sys1";
let MODAL_OPEN_SEQ = 0;
let ACTIVE_CHARTS = [];
let INTRADAY_INST = null;
let ZOOM_INST = null;
let AUTO_LIVE = true;
let LIVE_TIMER = null;
let LAST_LIVE_STR = "等待刷新";
let LAST_SYNC_STR = "";
let LAST_WAKE_SYNC_MS = Date.now();
let TOAST_TIMER = null;
let TOAST_RETRY_FN = null;
let CLOUD_TRACK_TIMER = null;
let NEWS_ITEMS = [];
let NEWS_FILTER = "all";
let IS_COMPACT_VIEW = window.innerWidth < 680;
let GH_QUEUE = Promise.resolve();

function esc(s) {
  return String(s == null ? "" : s)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}
function utf8ToB64(str) {
  const bytes = new TextEncoder().encode(str);
  let bin = "";
  for (let i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i]);
  return btoa(bin);
}
function b64ToUtf8(b64) {
  const bin = atob(String(b64 || "").replace(/\s/g, ""));
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  return new TextDecoder().decode(bytes);
}
function getBjNow() {
  const d = new Date(Date.now() + 8 * 3600000);
  const p = n => String(n).padStart(2, "0");
  return {
    date: `${d.getUTCFullYear()}-${p(d.getUTCMonth() + 1)}-${p(d.getUTCDate())}`,
    hm: `${p(d.getUTCHours())}:${p(d.getUTCMinutes())}`,
    time: `${p(d.getUTCHours())}:${p(d.getUTCMinutes())}:${p(d.getUTCSeconds())}`,
    full: `${d.getUTCFullYear()}-${p(d.getUTCMonth() + 1)}-${p(d.getUTCDate())} ${p(d.getUTCHours())}:${p(d.getUTCMinutes())}:${p(d.getUTCSeconds())}`,
    mins: d.getUTCHours() * 60 + d.getUTCMinutes(),
    dow: d.getUTCDay(),
  };
}
function parseWan(v) {
  if (v === null || v === undefined) return NaN;
  const s = String(v).trim().replace(/,/g, "");
  if (!s) return NaN;
  const m = s.match(/[-+]?\d+(?:\.\d+)?/);
  if (!m) return NaN;
  const num = parseFloat(m[0]);
  return s.includes("亿") ? num * 10000 : num;
}
function fmtWan(v) {
  if (v === null || v === undefined || isNaN(Number(v))) return "未查";
  const n = Number(v), sg = n > 0 ? "+" : (n < 0 ? "-" : ""), a = Math.abs(n);
  return a >= 10000 ? `${sg}${(a / 10000).toFixed(2)}亿` : `${sg}${a.toFixed(0)}万`;
}
function fmtRmb(v) {
  const n = Math.round(Number(v || 0));
  return `¥${n.toLocaleString()}`;
}
function fmtWanMoney(v) {
  const w = Number(v || 0) / 10000;
  return w >= 1 ? `${w.toFixed(w % 1 === 0 ? 0 : 1)}万` : `${Math.round(Number(v || 0))}元`;
}
function getPrefix(code) {
  const c = String(code || "").trim();
  return (c.startsWith("6") || c.startsWith("9")) ? "sh" : "sz";
}
function showToast(msg, mode = "busy", autoMs = 0, retryFn = null) {
  const bar = document.getElementById("toastBar");
  const el = document.getElementById("toastMsg");
  const rBtn = document.getElementById("toastRetryBtn");
  if (!bar || !el) return;
  if (TOAST_TIMER) { clearTimeout(TOAST_TIMER); TOAST_TIMER = null; }
  TOAST_RETRY_FN = typeof retryFn === "function" ? retryFn : null;
  if (rBtn) rBtn.className = TOAST_RETRY_FN ? "toast-retry show" : "toast-retry";
  el.innerHTML = msg;
  bar.className = `toast-bar show ${mode}`;
  if (autoMs > 0) TOAST_TIMER = setTimeout(() => { bar.className = "toast-bar"; TOAST_RETRY_FN = null; }, autoMs);
}
function execToastRetry() {
  const fn = TOAST_RETRY_FN;
  hideToast();
  if (typeof fn === "function") fn();
}
function hideToast() {
  const bar = document.getElementById("toastBar");
  if (bar) bar.className = "toast-bar";
  TOAST_RETRY_FN = null;
}
function showCloudTracker(txt, cls = "") {
  const pill = document.getElementById("cloudProgPill");
  const el = document.getElementById("cloudProgTxt");
  if (!pill || !el) return;
  el.textContent = txt;
  pill.className = `cloud-prog-pill show ${cls}`;
}
function hideCloudTracker() {
  const pill = document.getElementById("cloudProgPill");
  if (pill) pill.className = "cloud-prog-pill";
  if (CLOUD_TRACK_TIMER) { clearInterval(CLOUD_TRACK_TIMER); CLOUD_TRACK_TIMER = null; }
}
function copyText(txt, label) {
  const val = String(txt || "").trim();
  if (!val) return;
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(val).then(() => showToast(`✅ 已复制 ${label || "内容"}：<b>${esc(val.slice(0, 26))}${val.length > 26 ? "…" : ""}</b>`, "done", 2400)).catch(() => _fallbackCopy(val, label));
  } else {
    _fallbackCopy(val, label);
  }
}
function _fallbackCopy(val, label) {
  const ta = document.createElement("textarea");
  ta.value = val; ta.style.position = "fixed"; ta.style.opacity = "0";
  document.body.appendChild(ta); ta.select();
  try { document.execCommand("copy"); showToast(`✅ 已复制 ${label || "内容"}`, "done", 2400); } catch (_) { alert("请手动复制：" + val); }
  ta.remove();
}
function isModalOrInputBusy() {
  const ae = document.activeElement;
  if (ae && (ae.tagName === "INPUT" || ae.tagName === "TEXTAREA" || ae.tagName === "SELECT")) return true;
  if (document.querySelector(".modal-bg.show")) return true;
  return false;
}
let PENDING_BG_REDRAW = false;
function openModal(id) {
  const el = document.getElementById(id);
  if (!el) return;
  if (id === "addModal") {
    const inp = document.getElementById("addInput");
    if (inp) { inp.disabled = false; inp.readOnly = false; }
  }
  el.classList.add("show");
}
function closeModal(id) {
  const el = document.getElementById(id);
  if (el) el.classList.remove("show");
  if (PENDING_BG_REDRAW && !isModalOrInputBusy()) {
    PENDING_BG_REDRAW = false;
    const dInp = document.getElementById("diagSearchInput");
  if (dInp) {
    dInp.addEventListener("keydown", e => {
      if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); submitDiagStudio(); }
    });
    dInp.addEventListener("blur", () => {
      if (PENDING_BG_REDRAW && !isModalOrInputBusy()) { PENDING_BG_REDRAW = false; renderAll(); }
    });
  }
  renderAll();
  }
}
function openMoreDrawer() { const el = document.getElementById("moreDrawerBg"); if (el) el.classList.add("show"); }
function closeMoreDrawer() { const el = document.getElementById("moreDrawerBg"); if (el) el.classList.remove("show"); }
function toggleMoreTools() { openMoreDrawer(); }

function applySkin(skinKey, silent = false) {
  const hit = LUX_SKINS.find(s => s.key === skinKey) || LUX_SKINS[0];
  ACTIVE_SKIN = hit.key;
  document.documentElement.setAttribute("data-theme", ACTIVE_SKIN);
  try { localStorage.setItem(KEY_SKIN, ACTIVE_SKIN); } catch (_) {}
  const btn = document.getElementById("btnSkinPick");
  if (btn) btn.textContent = `🎨 ${hit.shortName} ▾`;
  renderSkinGrid();
  if (!silent) showToast(`✨ 已切换为「${hit.title}」高定皮肤！`, "done", 2200);
}
function renderSkinGrid() {
  const wrap = document.getElementById("skinGridWrap");
  if (!wrap) return;
  wrap.innerHTML = LUX_SKINS.map(s => `
    <div class="skin-card ${ACTIVE_SKIN === s.key ? 'active' : ''}" onclick="applySkin('${s.key}')">
      <div class="skin-swatch">${s.colors.map(col => `<i style="background:${col};"></i>`).join("")}</div>
      <div class="skin-nm">${esc(s.title)}${ACTIVE_SKIN === s.key ? ' ✓' : ''}</div>
      <div class="skin-ds">${esc(s.desc)}</div>
    </div>
  `).join("");
}
function openSkinModal() {
  renderSkinGrid();
  openModal("skinModal");
}

function sanitizePat(raw) {
  const s = String(raw || "").trim();
  const m = s.match(/(?:ghp|github_pat)_[A-Za-z0-9_]+/);
  return m ? m[0] : s.replace(/[^\x21-\x7E]/g, "");
}
function getPat() { return sanitizePat(localStorage.getItem(KEY_PAT) || ""); }
function updateBindBtn() {
  const b = document.getElementById("btnBind");
  if (b) b.textContent = getPat() ? "🔑 遥控已绑定" : "⚙️ 绑定遥控器";
}
function openAlarmHealthModal() {
  const body = document.getElementById("alarmHealthBody");
  const batBtn = document.getElementById("btnBatteryOpt");
  if (!body) return;
  if (window.AndroidBridge && typeof window.AndroidBridge.getAlarmHealthJson === "function") {
    try {
      const st = JSON.parse(window.AndroidBridge.getAlarmHealthJson() || "{}");
      if (batBtn) batBtn.style.display = "inline-block";
      body.innerHTML = `
        <div style="background:#f8fafc;border:1px solid #cbd5e1;border-radius:10px;padding:10px;margin-bottom:8px;">
          <div><b>1. 通知权限：</b>${st.notif_ok ? '<span style="color:#15803d;font-weight:800;">🟢 已开启（支持横幅/响铃/震动）</span>' : '<span style="color:#dc2626;font-weight:800;">🔴 未开启（请点下方开启）</span>'}</div>
          <div><b>2. 后台防杀白名单：</b>${st.battery_ok ? '<span style="color:#15803d;font-weight:800;">🟢 已设为电池无限制（熄屏稳跑）</span>' : '<span style="color:#d97706;font-weight:800;">⚠️ 尚未加入白名单（点左下角一键开启）</span>'}</div>
          <div><b>3. 每日自动唤醒：</b><b>${esc(st.next_wake || "下个交易日 09:25")}</b> 自动启动，15:05 自动休眠省电</div>
          <div><b>4. 当前闹钟状态：</b>${st.service_running ? '<span style="color:#15803d;font-weight:800;">🟢 盘中15秒实时守护运行中</span>' : (st.is_trading_now ? '🟡 盘中待命中' : '😴 非交易时段休眠中（零耗电）')}</div>
          <div><b>5. 当前监控范围：</b>持仓 <b>${st.hold_cnt || 0}</b> 只 ＋ 待买/蓄势 <b>${st.buy_cnt || 0}</b> 只 ＋ 7×24黑天鹅新闻雷达</div>
        </div>
        <div style="font-size:11.6px;color:#475569;">
          已全面覆盖：<b>硬止损(-4.5%/-5.2%/-6.5%)、次日-2%压均价速砍、+3%卖半、回踩保本、破10日均线、满2/5/20天到期、四核浅绿低吸、锁筹首板水下低吸/砸穿作废、底部起爆尾盘确认、蓄势点火及黑天鹅新闻</b>。
        </div>
      `;
    } catch (e) {
      body.innerHTML = `读取闹钟状态异常：${esc(e.message)}`;
    }
  } else {
    if (batBtn) batBtn.style.display = "none";
    body.innerHTML = `
      <div style="background:#fffbeb;border:1px solid #fcd34d;border-radius:10px;padding:10px;color:#92400e;">
        <b>ℹ️ 当前在普通浏览器中打开（或 APP 版本低于 v1.1.0）</b><br>
        原生 15 秒实时买卖点/破位闹钟与每日 09:25 自动唤醒需在最新版 <b>「双核驾驶舱 v1.1.0」安卓 APP</b> 内运行。<br>
        升级安装 v1.1.0 后点此按钮即可查看权限体检并当场测铃！
      </div>
    `;
  }
  openModal("alarmModal");
}

function runAppTestNotification() {
  if (window.AndroidBridge && typeof window.AndroidBridge.testAlarmNotification === "function") {
    const res = window.AndroidBridge.testAlarmNotification();
    if (res === "OK") {
      showToast("🔔 第1条测试通知已发出！请立刻熄屏锁屏，3秒后将收到第2条模拟实盘买卖点强提醒！", "done", 5500);
    } else if (window.AndroidBridge.openNotificationSettings) {
      window.AndroidBridge.openNotificationSettings();
    }
  } else {
    showToast("ℹ️ 请在「双核驾驶舱 v1.1.0」安卓 APP 内点击测铃", "warn", 3500);
  }
}

function openAppBatterySettings() {
  if (window.AndroidBridge && typeof window.AndroidBridge.openBatteryOptimizationSettings === "function") {
    window.AndroidBridge.openBatteryOptimizationSettings();
  } else {
    showToast("ℹ️ 请在「双核驾驶舱 v1.1.0」安卓 APP 内使用此按钮", "warn", 3000);
  }
}

function openPatModal() {
  document.getElementById("patInput").value = getPat();
  openModal("patModal");
}
function savePat() {
  const p = sanitizePat(document.getElementById("patInput").value);
  if (!p || p.length < 15) return alert("请输入有效的 ghp_ 遥控钥匙");
  localStorage.setItem(KEY_PAT, p);
  updateBindBtn(); closeModal("patModal");
  showToast("✅ 遥控钥匙已保存！", "done", 2600);
}
function clearPat() {
  localStorage.removeItem(KEY_PAT);
  updateBindBtn(); closeModal("patModal");
  showToast("已清除本机遥控钥匙", "warn", 2600);
}
function requirePat() {
  if (!getPat()) {
    showToast("⚠️ 该操作需同步云端，请先绑定遥控钥匙", "warn", 3500);
    openPatModal();
    return false;
  }
  return true;
}
async function ghReq(path, method = "GET", body = null) {
  const pat = getPat();
  if (!pat) throw new Error("未绑定遥控钥匙");
  if (!REPO || REPO.indexOf("/") === -1) throw new Error("未识别到仓库名");
  const suf = path ? "/" + path.replace(/^\/+/, "") : "";
  const sep = suf.includes("?") ? "&" : "?";
  const url = `https://api.github.com/repos/${REPO}${suf}${method === "GET" ? sep + "_=" + Date.now() : ""}`;
  const opts = { method, headers: { "Authorization": "Bearer " + pat, "Accept": "application/vnd.github+json" } };
  if (body) { opts.headers["Content-Type"] = "application/json"; opts.body = JSON.stringify(body); }
  const resp = await fetch(url, opts);
  if (resp.status === 204) return {};
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) { const e = new Error(data.message || ("HTTP " + resp.status)); e.status = resp.status; throw e; }
  return data;
}
async function ghGetJson(filePath) {
  const res = await ghReq(`contents/${filePath}?ref=main`);
  if (res && res.content) return { sha: res.sha, data: JSON.parse(b64ToUtf8(res.content)) };
  const rawResp = await fetch(`https://api.github.com/repos/${REPO}/contents/${filePath}?ref=main&_=${Date.now()}`, {
    headers: { "Authorization": "Bearer " + getPat(), "Accept": "application/vnd.github.raw" }
  });
  return { sha: res ? res.sha : null, data: await rawResp.json() };
}
function ghUpdateJson(filePath, modifierFn, msg, defaultVal = []) {
  const run = GH_QUEUE.then(async () => {
    for (let a = 0; a < 3; a++) {
      let sha = null, cur = defaultVal;
      try { const r = await ghGetJson(filePath); sha = r.sha; cur = r.data; }
      catch (e) { if (e.status !== 404) throw e; }
      const next = modifierFn(cur);
      try {
        const payload = { message: msg, content: utf8ToB64(JSON.stringify(next, null, 2)), branch: "main" };
        if (sha) payload.sha = sha;
        await ghReq(`contents/${filePath}`, "PUT", payload);
        return next;
      } catch (e) {
        if ((e.status === 409 || e.status === 422) && a < 2) { await new Promise(r => setTimeout(r, 400 * (a + 1))); continue; }
        throw e;
      }
    }
  });
  GH_QUEUE = run.catch(() => {});
  return run;
}
async function resolveWorkflowId() {
  const res = await ghReq("actions/workflows");
  const list = (res.workflows || []).filter(w => w.state === "active");
  const hit = list.find(w => (w.path || "").endsWith("/system.yml")) || list[0];
  if (!hit) throw new Error("未找到启用的 system.yml 工作流");
  return hit.id;
}
async function persistStateToGitHub() {
  if (!getPat() || !REPO) return false;
  try {
    await ghUpdateJson("docs/data.json", () => STATE, "同步双系统驾驶舱状态", {});
    return true;
  } catch (e) { console.log("同步data.json跳过:", e.message); return false; }
}

function getSoldTombstones() {
  try {
    const obj = JSON.parse(localStorage.getItem(KEY_SOLD_TOMBSTONE) || "{}");
    const now = Date.now(), clean = {};
    Object.entries(obj || {}).forEach(([k, ts]) => { if ((now - Number(ts || 0)) < 7 * 86400 * 1000) clean[k] = ts; });
    return clean;
  } catch (_) { return {}; }
}
function markSoldTombstone(code) {
  const m = getSoldTombstones();
  m[String(code).trim()] = Date.now();
  try { localStorage.setItem(KEY_SOLD_TOMBSTONE, JSON.stringify(m)); } catch (_) {}
}
function clearSoldTombstone(code) {
  const m = getSoldTombstones();
  delete m[String(code).trim()];
  try { localStorage.setItem(KEY_SOLD_TOMBSTONE, JSON.stringify(m)); } catch (_) {}
}
function getLocalHoldMap() {
  try { return JSON.parse(localStorage.getItem(KEY_HOLD) || "{}"); } catch (_) { return {}; }
}
function saveLocalHoldMap(mp) {
  try { localStorage.setItem(KEY_HOLD, JSON.stringify(mp || {})); } catch (_) {}
}
function getLocalWatchMap() {
  try { return JSON.parse(localStorage.getItem(KEY_LOCAL_WATCH) || "{}"); } catch (_) { return {}; }
}
function saveLocalWatchMap(mp) {
  try { localStorage.setItem(KEY_LOCAL_WATCH, JSON.stringify(mp || {})); } catch (_) {}
}
function getLocalLwMap() {
  try {
    const obj = JSON.parse(localStorage.getItem(KEY_LW) || "{}");
    const td = String((STATE && STATE.trade_date) || getBjNow().date);
    if (obj && obj.date && obj.date < td) return {};
    return (obj && obj.map) ? obj.map : {};
  } catch (_) { return {}; }
}
function saveLocalLwMap(mp) {
  const td = String((STATE && STATE.trade_date) || getBjNow().date);
  try { localStorage.setItem(KEY_LW, JSON.stringify({ date: td, map: mp || {} })); } catch (_) {}
}
function getLocalLwPts() {
  try {
    const obj = JSON.parse(localStorage.getItem(KEY_LW_PTS) || "{}");
    const td = String((STATE && STATE.trade_date) || getBjNow().date);
    if (obj && obj.date === td && obj.stocks) return obj.stocks;
  } catch (_) {}
  return {};
}
function appendLocalLwPt(code, mpW, apW, px, amtW, tsStr) {
  const td = String((STATE && STATE.trade_date) || getBjNow().date);
  const stocks = getLocalLwPts();
  const c = String(code).trim();
  const arr = Array.isArray(stocks[c]) ? stocks[c] : [];
  const pt = { ts: tsStr, px: Number(px || 0), amt: Number(amtW || 0), mp: Number(mpW || 0), ap: Number(apW || 0) };
  if (arr.length && arr[arr.length - 1].ts === tsStr) arr[arr.length - 1] = pt;
  else arr.push(pt);
  stocks[c] = arr.slice(-120);
  try { localStorage.setItem(KEY_LW_PTS, JSON.stringify({ date: td, stocks })); } catch (_) {}
  return stocks[c];
}

function _tradeMinGapJs(tsOld, tsNew) {
  const p = (s) => {
    const m = String(s || "").match(/(\d{1,2}):(\d{2})/);
    return m ? (parseInt(m[1], 10) * 60 + parseInt(m[2], 10)) : null;
  };
  const m1 = p(tsOld), m2 = p(tsNew);
  if (m1 === null || m2 === null || m2 < m1) return 0;
  let raw = m2 - m1;
  const t1 = 11 * 60 + 30, t2 = 13 * 60;
  if (m1 <= t1 && m2 >= t2) raw -= 90;
  return Math.max(0, raw);
}

// 全站 K 线图纯汉字标注强制净化器（铁律：K线与副图内部严禁出现阿拉伯数字或英文代码标志）
const CN_MARK_MAP = {
  "1": "一", "2": "二", "3": "三", "4": "四", "5": "五", "6": "六",
  "B": "买", "BUY": "买", "S": "卖", "SELL": "卖",
  "QI": "启", "LOW_QI": "启", "DI": "底", "DI_TO_QI": "底",
  "TU": "突", "TU_6L": "突", "XI": "吸", "XI_4L": "吸",
  "GONG": "攻", "TUI": "推", "PO": "破", "LUO": "落",
  "ZHA": "炸", "LEI": "雷", "LONG": "龙", "DRAGON": "龙",
  "F05": "首", "COND_F05_LOCK": "首", "LOCK": "锁",
  "F01": "起", "COND_F01_VCP": "起", "VCP": "起",
  "T0": "启", "T1": "吸", "L1": "一", "L2": "二", "L3": "三", "L4": "四", "L5": "五", "L6": "六",
};
const CN_DIGIT_MAP = { "0": "零", "1": "一", "2": "二", "3": "三", "4": "四", "5": "五", "6": "六", "7": "七", "8": "八", "9": "九" };
function toCnChartMark(raw) {
  const s = String(raw == null ? "" : raw).trim();
  if (!s) return "";
  const up = s.toUpperCase();
  if (CN_MARK_MAP[up]) return CN_MARK_MAP[up];
  // 去掉任何残余英文，并将单个数字转汉字，确保 K 线上 100% 纯汉字
  const noEng = s.replace(/[A-Za-z_]+/g, "").replace(/[0-9]/g, d => CN_DIGIT_MAP[d] || "").trim();
  return noEng || "启";
}

function fmtShortTs(ts) {
  const s = String(ts || "").trim();
  if (!s) return "";
  const mFull = s.match(/(\d{4})-(\d{2})-(\d{2})[ T](\d{2}:\d{2})/);
  if (mFull) {
    const td = getBjNow().date;
    const dStr = `${mFull[1]}-${mFull[2]}-${mFull[3]}`;
    return dStr === td ? mFull[4] : `${mFull[2]}-${mFull[3]} ${mFull[4]}`;
  }
  const mHm = s.match(/(\d{2}:\d{2})/);
  return mHm ? mHm[1] : s.slice(0, 11);
}

// 1:1 对齐 core_v98 V19.4「三档硬隔离」计分：四核主战<=100 / 观察蓄势<=65 / 无信号自选<=59
function calcSys1RankScoreJs(r, mp, ap, amtW) {
  const pt = String(r.pool_type || "DIAG");
  const isCore = ["LOW_QI", "TU_6L", "DI_TO_QI", "XI_4L"].includes(pt);
  const isObs = ["KW_RES", "BOX_BREAK", "GAP_BREAK", "DRAGON", "COIL_PREP"].includes(pt);
  const rawBase = Number(r.focus_score || r.health_score || 0);
  const base = isCore ? Math.min(Math.max(rawBase, 0), 65) : (isObs ? Math.min(Math.max(rawBase, 0), 54) : Math.min(Math.max(rawBase, 0), 45));
  const capMax = isCore ? 100 : (isObs ? 65 : 59);
  const tot = mp + ap;
  const hasAmt = amtW > 0;
  const amt = Math.max(amtW, 1.0);
  const apPct = hasAmt ? (ap / amt * 100.0) : 0.0;
  const totPct = hasAmt ? (tot / amt * 100.0) : 0.0;
  let lwSc = 0.0;

  if (isCore || pt === "BOX_BREAK" || pt === "GAP_BREAK") {
    if (mp > 0 && ap < 0) lwSc = -25.0;
    else if (mp > 0 && ap > 0) lwSc = 18.0 + (hasAmt ? Math.min(totPct * 3.0, 17.0) : Math.min(tot / 180.0, 17.0));
    else if (ap > 0 && mp <= 0) lwSc = (tot >= 0 || ap >= Math.abs(mp) * 0.55) ? (14.0 + (hasAmt ? Math.min(apPct * 2.8, 16.0) : Math.min(ap / 200.0, 16.0))) : 2.0;
    else lwSc = ((hasAmt && totPct <= -1.5) || tot <= -500.0) ? -22.0 : -6.0;
  } else if (pt === "COIL_PREP") {
    if (mp > 0 && ap > 0) lwSc = 11.0;
    else if (ap > 0 && mp <= 0) lwSc = tot >= 0 ? 8.0 : 2.0;
    else if ((mp > 0 && ap < 0) || (mp < 0 && ap < 0)) lwSc = -18.0;
    else lwSc = tot < 0 ? -8.0 : 0.0;
  } else if (pt === "DRAGON") {
    if (mp > 0 && ap < 0) lwSc = -25.0;
    else if (mp > 0 && ap > 0) lwSc = (!hasAmt || totPct >= 1.2) ? (12.0 + (hasAmt ? Math.min(totPct * 2.0, 8.0) : Math.min(tot / 250.0, 8.0))) : 4.0;
    else if (ap > 0 && mp <= 0) lwSc = ((tot >= 0 || ap >= Math.abs(mp) * 0.70) && (!hasAmt || apPct >= 1.2)) ? (10.0 + (hasAmt ? Math.min(apPct * 1.8, 7.0) : Math.min(ap / 250.0, 7.0))) : -12.0;
    else lwSc = -20.0;
  } else {
    if (mp > 0 && ap < 0) lwSc = -18.0;
    else if (mp > 0 && ap > 0) lwSc = (hasAmt && totPct < 1.2) ? Math.min(totPct * 3.0, 5.0) : (8.0 + (hasAmt ? Math.min(totPct * 1.5, 6.0) : Math.min(tot / 300.0, 6.0)));
    else if (ap > 0 && mp <= 0) {
      if (hasAmt && apPct < 1.2) lwSc = Math.min(apPct * 2.5, 4.0);
      else if (tot >= 0) lwSc = 7.0 + (hasAmt ? Math.min(apPct * 1.5, 5.0) : Math.min(ap / 300.0, 5.0));
      else if (ap >= Math.abs(mp) * 0.65) lwSc = Math.min(3.0 + (hasAmt ? apPct * 0.8 : ap / 500.0), 6.0);
      else lwSc = -10.0;
    } else lwSc = -18.0;
  }
  return Math.max(0, Math.min(capMax, Math.round(base + lwSc)));
}


// 1:1 对齐后端 watch_dashboard.py「六维全息诊股评分（满分100分，手机本地与云端同一公式）」
function calcSixDimDiagJs(bars, r, da, lw) {
  const d = da || {};
  const l = lw || (r && r.lw_3layer) || {};
  const C = Array.isArray(bars) ? bars.map(b => b[2]) : [];
  const n = C.length;

  // 1) 低位安全垫 (20分)
  let pos250 = Number((r && r.pos_250) != null ? r.pos_250 : 50);
  if (n >= 25 && (r == null || r.pos_250 == null)) {
    const hiA = Math.max(...C), loA = Math.min(...C);
    pos250 = hiA > loA ? Math.round(((C[n - 1] - loA) / (hiA - loA) * 100) * 10) / 10 : 50;
  }
  const devPk = Number(d.dev_peak_pct != null ? d.dev_peak_pct : 0);
  let gain60 = Number((r && r.gain60) != null ? r.gain60 : 0);
  if (n >= 60 && (r == null || r.gain60 == null)) {
    const c60 = C[n - 60];
    gain60 = c60 > 0 ? Math.round(((C[n - 1] - c60) / c60 * 100) * 10) / 10 : 0;
  }
  let s1 = 0;
  s1 += pos250 <= 35 ? 9 : (pos250 <= 55 ? 7 : (pos250 <= 72 ? 4 : 1));
  if (devPk >= -4 && devPk <= 8) s1 += 7;
  else if (devPk >= -10 && devPk <= 13) s1 += 4;
  else if (devPk >= 16) s1 -= 3;
  else s1 += 2;
  if (gain60 >= -15 && gain60 <= 18) s1 += 4;
  else if (gain60 <= 35) s1 += 2;
  else if (gain60 >= 55) s1 -= 3;
  s1 = Math.max(0, Math.min(20, Math.round(s1)));
  const t1 = `年线位${Math.round(pos250)}% · 距主峰${devPk >= 0 ? "+" : ""}${devPk.toFixed(1)}%`;

  // 2) 筹码与盈亏比 (25分)
  const scr = Number(d.scr != null ? d.scr : ((r && r.scr) != null ? r.scr : 18));
  const ov = Number(d.ov_2_12_pct != null ? d.ov_2_12_pct : 18);
  const sup = Number(d.sup_0_10_pct != null ? d.sup_0_10_pct : 30);
  const rr = Number(d.rr_space != null ? d.rr_space : 1.2);
  let s2 = 0;
  s2 += ov <= 8 ? 8 : (ov <= 15 ? 6 : (ov <= 22 ? 3 : 0));
  s2 += rr >= 2.0 ? 7 : (rr >= 1.4 ? 5 : (rr >= 1.0 ? 3 : 0));
  s2 += scr <= 11.5 ? 5 : (scr <= 15.5 ? 4 : (scr <= 20 ? 2 : 1));
  s2 += sup >= 50 ? 5 : (sup >= 28 ? 3 : 1);
  if (ov >= 25 || rr < 0.85) s2 = Math.min(s2, 6);
  s2 = Math.max(0, Math.min(25, Math.round(s2)));
  const t2 = `压顶${ov.toFixed(1)}% · 盈亏比${rr.toFixed(1)}:1`;

  // 3) 周日双周期趋势 (15分：零成本由日K合成周K MA5/MA10)
  let wkBull = false, wkFlat = true;
  if (n >= 35) {
    const wkC = [];
    for (let k = n - 1; k >= 0; k -= 5) wkC.push(C[k]);
    wkC.reverse();
    if (wkC.length >= 10) {
      const w5 = wkC.slice(-5).reduce((a, b) => a + b, 0) / 5.0;
      const w10 = wkC.slice(-10).reduce((a, b) => a + b, 0) / 10.0;
      const wNow = wkC[wkC.length - 1];
      wkBull = (wNow >= w5 && w5 >= w10 * 0.992);
      wkFlat = (wNow >= w10 * 0.97);
    }
  }
  const lights = Number((r && r.lights) || 0);
  let s3 = (wkBull ? 7 : (wkFlat ? 4 : 1)) + Math.min(Math.max(lights, 0), 6);
  if (lights >= 5 && wkBull) s3 += 2;
  else if (lights >= 3 && wkFlat) s3 += 1;
  s3 = Math.max(0, Math.min(15, Math.round(s3)));
  const t3 = `周线${wkBull ? "多头" : (wkFlat ? "走平" : "空头")} · ${lights}灯亮`;

  // 4) 量价吸筹结构 (15分)
  const udv10 = Number(d.udv10 != null ? d.udv10 : 1.0);
  const vwapHold = (r && r.vwap_hold === false) ? false : true;
  let s4 = 0;
  s4 += udv10 >= 1.35 ? 9 : (udv10 >= 1.15 ? 7 : (udv10 >= 0.92 ? 4 : 1));
  s4 += vwapHold ? 4 : 1;
  if (lights >= 4 && udv10 >= 1.15) s4 += 2;
  s4 = Math.max(0, Math.min(15, Math.round(s4)));
  const t4 = `十日量比${udv10.toFixed(2)}倍 · ${vwapHold ? "稳均价" : "压均价"}`;

  // 5) 老王主力真伪 (15分)
  const hasLw = Boolean(l.has_lw);
  const lwTier = String(l.tier || "none");
  let s5 = 7, t5 = "待验老王";
  if (hasLw) {
    if (lwTier === "green") {
      const tp = Number(l.tot_pct != null ? l.tot_pct : 1.0);
      s5 = tp >= 3.0 ? 15 : (tp >= 1.0 ? 13 : 11);
      t5 = "明暗盘真流入";
    } else if (lwTier === "yellow") {
      s5 = 6; t5 = "分歧警戒带";
    } else {
      s5 = 0; t5 = "暗盘出逃红牌";
    }
  }

  // 6) 基本面与主线 (10分)
  const isLoss = Boolean(r && r.is_loss);
  const hasRisk = Boolean(r && r.has_fatal_risk);
  const secBadge = String((r && r.sys1_card && r.sys1_card.sec_badge) || "");
  const isLone = secBadge.includes("孤狼");
  const isRes = secBadge.includes("共振");
  const s6 = (isLoss || hasRisk) ? 0 : (isRes ? 10 : (isLone ? 4 : 7));
  const t6 = (isLoss || hasRisk) ? "排雷/亏损硬伤" : (isRes ? "主线同业共振" : (isLone ? "弱势板块孤狼" : "基本面安全"));

  let total = s1 + s2 + s3 + s4 + s5 + s6;
  if (hasLw && lwTier === "red") total = Math.min(total, 39);
  if (hasRisk || isLoss) total = Math.min(total, 35);
  total = Math.max(5, Math.min(100, Math.round(total)));

  let grade = "较弱/否决·暂不介入", tone = "bad";
  if (total >= 78 && lwTier !== "red") { grade = "极佳·低位轻压重点盯"; tone = "good"; }
  else if (total >= 62 && lwTier !== "red") { grade = "良好·可跟踪等拐点"; tone = "wait"; }
  else if (total >= 46 && lwTier !== "red") { grade = "一般·观察勿盲追"; tone = "warn"; }

  return {
    total, grade, tone, summary: `诊${total}分 · ${grade}`,
    dims: [
      { k: "pos", name: "低位安全垫", sc: s1, max: 20, tip: t1 },
      { k: "chip", name: "筹码与盈亏比", sc: s2, max: 25, tip: t2 },
      { k: "trend", name: "周日双周期", sc: s3, max: 15, tip: t3 },
      { k: "vol", name: "量价吸筹", sc: s4, max: 15, tip: t4 },
      { k: "lw", name: "老王主力", sc: s5, max: 15, tip: t5 },
      { k: "fund", name: "基本面主线", sc: s6, max: 10, tip: t6 },
    ],
  };
}

function buildDiag6dCardHtml(d6) {
  if (!d6 || !Array.isArray(d6.dims) || !d6.dims.length) return "";
  const rowsHtml = d6.dims.map(it => {
    const pct = Math.max(0, Math.min(100, Math.round((Number(it.sc || 0) / Math.max(Number(it.max || 1), 1)) * 100)));
    const fCls = pct >= 72 ? "hi" : (pct <= 35 ? "lo" : "");
    return `
      <div class="d6-row">
        <div class="d6-top"><span>${esc(it.name)}</span><span class="d6-sc">${it.sc}/${it.max}</span></div>
        <div class="d6-bar"><div class="d6-fill ${fCls}" style="width:${pct}%;"></div></div>
        <div class="d6-tip">${esc(it.tip || "")}</div>
      </div>
    `;
  }).join("");
  return `
    <div class="d6-card">
      <div class="d6-hd">
        <div class="d6-title">🎯 六维全息诊股雷达（独立自选百分制）</div>
        <span class="d6-tot ${esc(d6.tone || '')}">诊 ${d6.total}分 · ${esc(d6.grade || '')}</span>
      </div>
      <div class="d6-grid">${rowsHtml}</div>
    </div>
  `;
}

function recalcRowAfterLaowangJs(r) {
  const mpW = parseWan(r.lw_mingpan), apW = parseWan(r.lw_anpan);
  const hasLw = !isNaN(mpW) || !isNaN(apW);
  if (!hasLw) return;
  const mp = isNaN(mpW) ? 0 : mpW, ap = isNaN(apW) ? 0 : apW, tot = mp + ap;
  r.lw_total = Math.round(tot * 100) / 100;
  const amtW = Number(r.raw_amt_wan || r.amt_wan || 0);
  const totPct = amtW > 0 ? Math.round((tot / amtW * 100) * 100) / 100 : null;
  const isHold = Number(r.hold_cost || 0) > 0;
  const isT1 = Boolean(r.is_t1_dip_watch);

  let tier = "green", veto = "";
  if (mp > 0 && ap < 0) {
    tier = "red"; veto = `老王明盘拉升${fmtWan(mp)}、暗盘偷跑${fmtWan(ap)}，典型明拉暗砸诱多出货`;
  } else if (isT1) {
    if ((totPct !== null && totPct <= -3.0) || (totPct === null && tot <= -500)) {
      tier = "red"; veto = `低吸日老王全天净流出${fmtWan(tot)}${totPct !== null ? `（占成交${totPct.toFixed(1)}%，超-3%红线）` : ""}`;
    } else if (totPct !== null && totPct <= -1.5) tier = "yellow";
  } else if (!isHold) {
    if ((totPct !== null && totPct <= -1.8) || (totPct === null && tot <= -500)) {
      tier = "red"; veto = `启动日老王净流出${fmtWan(tot)}${totPct !== null ? `（占成交${totPct.toFixed(1)}%）` : ""}，主力并未真金进场`;
    } else if (!(ap > 0 && (mp > 0 || tot >= 0 || ap >= Math.abs(mp) * 0.55))) {
      tier = "red"; veto = `启动日暗盘${fmtWan(ap)}、明盘${fmtWan(mp)}，未达主力真流入标准`;
    }
  }

  const pts = (getLocalLwPts()[String(r.code).trim()]) || [];
  let shortBadge = "⚪ 待间隔5分钟复验", shortText = "仅1次快照，隔5~10分钟再验一次即可看清短线强弱";
  if (pts.length >= 2) {
    const cur = pts[pts.length - 1];
    let base = null, gm = 0;
    for (let i = pts.length - 2; i >= 0; i--) {
      const g = _tradeMinGapJs(pts[i].ts, cur.ts);
      if (g >= 5) { base = pts[i]; gm = g; break; }
    }
    if (!base) {
      const gl = _tradeMinGapJs(pts[pts.length - 2].ts, cur.ts);
      shortBadge = `⚪ 间隔仅${gl}分(防抖保护)`;
      shortText = `距上次仅隔${gl}分钟（不足5分钟防抖门槛），暂不判短线比率`;
    } else {
      const dAmt = Number(cur.amt || 0) - Number(base.amt || 0);
      const dAp = Number(cur.ap || 0) - Number(base.ap || 0);
      if (dAmt < 200) {
        shortBadge = `⚪ 近${gm}分成交偏小(${dAmt.toFixed(0)}万)`;
        shortText = `近${gm}分钟新增成交仅${dAmt.toFixed(0)}万（低于200万防抖线），暂不判比率`;
      } else {
        const ab = Math.round(dAp / dAmt * 1000) / 10;
        if (ab >= 8.0) { shortBadge = `↗ 近${gm}分强承接(+${ab}%)`; shortText = `近${gm}分钟暗盘净增${fmtWan(dAp)}（吸筹率+${ab}%），承接明显变强`; }
        else if (ab <= -5.0) { shortBadge = `↘ 近${gm}分承接转弱(${ab}%)`; shortText = `近${gm}分钟暗盘净流出${fmtWan(dAp)}（占比${ab}%），承接正在变弱`; }
        else { shortBadge = `→ 近${gm}分盘口平稳(${ab >= 0 ? "+" : ""}${ab}%)`; shortText = `近${gm}分钟暗盘微变${fmtWan(dAp)}，多空均衡`; }
      }
    }
  }

  const pctStr = totPct !== null ? `（占全天成交${totPct >= 0 ? "+" : ""}${totPct.toFixed(1)}%）` : "";
  const dayBadge = tier === "red" ? `🔴 全天主力出逃${pctStr}` : (tier === "yellow" ? `🟡 全天分歧警戒${pctStr}` : `🟢 全天主力承接${pctStr}`);
  const dayText = tier === "red" ? `🔴 ${veto}` : (tier === "yellow" ? `🟡 明盘${fmtWan(mp)} / 暗盘${fmtWan(ap)}，合计${fmtWan(tot)}${pctStr}（处缓冲警戒带）` : `🟢 明盘${fmtWan(mp)} / 暗盘${fmtWan(ap)}，合计${fmtWan(tot)}${pctStr}，资金健康`);

  const prevLw3 = r.lw_3layer || {};
  r.lw_3layer = Object.assign({}, prevLw3, {
    has_lw: true, tier, veto_reason: veto, mp_wan: mp, ap_wan: ap, tot_wan: tot, tot_pct: totPct,
    day_badge: dayBadge, day_text: dayText,
    multi_badge: prevLw3.multi_badge || "⚪ 当日首验",
    short_badge: shortBadge, short_text: shortText,
    summary: `${dayText}。临盘：${shortBadge}。`,
  });

  // 同步重算四核波段100分制得分（技术0~65 + 老王-25~+35），彻底修复验老王后分数不涨的Bug！
  const newRankSc = calcSys1RankScoreJs(r, mp, ap, amtW);
  r.rank_score = newRankSc;
  if (r.sys1_card) r.sys1_card.rank_score = newRankSc;

  if (r.sys1_card && !isHold) {
    r.sys1_card.plain_diag = r.sys1_card.plain_diag || {};
    r.sys1_card.plain_diag.money_line = r.lw_3layer.summary;
    if (tier === "red") {
      const isCorePt = ["LOW_QI", "TU_6L", "DI_TO_QI", "XI_4L"].includes(String(r.pool_type || ""));
      const cappedRed = Math.min(newRankSc, isCorePt ? 40 : 35);
      r.rank_score = cappedRed; r.sys1_card.rank_score = cappedRed;
      r.sys1_card.status = "REJECT"; r.sys1_card.tone = "stop";
      r.sys1_card.allow_buy = false; r.sys1_card.show_position = false; r.sys1_card.suggested_pos_pct = 0;
      r.sys1_card.headline = "❌ 不合格·直接放弃（主力暗盘出逃）";
      r.sys1_card.plain_diag.action_line = `直接放弃，绝不买进！否决原因：${veto}。`;
      if (r.deep_audit) {
        r.deep_audit.pull_grade = "🔴 压顶/出逃·拉升困难";
        r.deep_audit.pull_tone = "bad";
        r.deep_audit.zone_text = `当前不适合买！实时老王资金已亮红灯（${veto}），强买上涨概率极低，请直接放弃！`;
      }
    } else if (r.sys1_card.status === "WAIT_LW") {
      const gate = STATE.g3_gate || {};
      if (gate.allow_open === false) {
        r.sys1_card.status = "MACRO_LOCK"; r.sys1_card.tone = "warn";
        r.sys1_card.allow_buy = false; r.sys1_card.show_position = false; r.sys1_card.suggested_pos_pct = 0;
        r.sys1_card.headline = "🚫 股票与资金合格 · 遇今日大盘/时间红锁暂不开仓";
        r.sys1_card.plain_diag.action_line = `个股与老王资金均已通过，但今日大盘/周五锁拦截（${(gate.lock_reasons || []).join(" ＋ ")}），等下个暖盘交易日再吸。`;
      } else {
        const bp = RISK_MODE === "aggressive" ? Number(r.sys1_card.pos_aggr_pct || 45) : Number(r.sys1_card.pos_cons_pct || 35);
        const effP = tier === "yellow" ? Math.round(bp * 0.5) : bp;
        r.sys1_card.status = isT1 ? "T1_WAIT_DIP" : "T0_READY";
        r.sys1_card.tone = "wait"; r.sys1_card.allow_buy = isT1; r.sys1_card.show_position = true; r.sys1_card.suggested_pos_pct = effP;
        const ru = r.sys1_card.ruler || {};
        r.sys1_card.headline = isT1 ? `🎯 今日可买 · 等09:45后回踩 ${ru.buy_lo}~${ru.buy_hi}(${effP}%仓)` : `📋 今日新选过关 · 明早低吸 ${ru.buy_lo}~${ru.buy_hi}`;
        r.sys1_card.plain_diag.action_line = `老王验资已通过！按 ${effP}% 仓位耐心等回踩 ${ru.buy_lo}~${ru.buy_hi} 浅绿区企稳低吸，严守止损线 ${ru.stop_line}。`;
      }
    }
  }
  // 同步更新六维全息诊股分（老王红灯硬锁<=39分，真流入立涨）
  if (r.deep_audit || r.diag_6d) {
    const kEntry = KLINE_MEM[String(r.code || "").trim()];
    r.diag_6d = calcSixDimDiagJs(kEntry ? kEntry.bars : null, r, r.deep_audit, r.lw_3layer);
  }
  // 独立重算首板与起爆 V19.3 暗盘加分（严格遵循 v19_3_core_strategy.py：首板+8/起爆+10，与四核打分100%隔离）
  if (r.sys2_card && r.sys2_card.matched && !isHold) {
    const h0 = (Array.isArray(r.sys2_hits) && r.sys2_hits[0]) ? r.sys2_hits[0] : null;
    if (h0 && h0.score != null && amtW > 0) {
      const dr0 = ap / amtW * 100.0;
      const br0 = mp / amtW * 100.0;
      const trap0 = (br0 >= 5.0 && dr0 <= -2.0);
      const isF05 = (r.sys2_card.cond_id === "COND_F05_LOCK");
      let bonus2 = 0;
      if (dr0 <= -3.0 || trap0) bonus2 = -99;
      else if ((isF05 && dr0 >= 1.5) || ((!isF05) && dr0 >= 1.0)) bonus2 = isF05 ? 8 : 10;
      r.sys2_card.score = Math.round((Number(h0.score) + bonus2) * 10) / 10;
    }
    r.sys2_card.plain_diag = r.sys2_card.plain_diag || {};
    r.sys2_card.plain_diag.money_line = r.lw_3layer.summary;
    if (tier === "red") {
      r.sys2_card.status = "REJECT"; r.sys2_card.tone = "stop";
      r.sys2_card.allow_buy = false; r.sys2_card.show_position = false; r.sys2_card.suggested_pos_pct = 0;
      r.sys2_card.headline = "❌ 暗盘/盘口否决 · 本次直接放弃";
      r.sys2_card.plain_diag.action_line = `老王实时资金亮红灯（${veto}），直接放弃不接飞刀！`;
    }
  }
}

function buildInstantWatchRow(code, name, qtInfo) {
  const c = String(code || "").trim();
  const nm = (qtInfo && qtInfo.name) || name || c;
  const px = Number((qtInfo && qtInfo.price) || 0);
  const chg = Number((qtInfo && qtInfo.change_pct) || 0);
  const mv = Number((qtInfo && qtInfo.mv) || 0);
  const hsl = (qtInfo && qtInfo.hsl != null) ? Number(qtInfo.hsl) : null;
  const amtW = Number((qtInfo && qtInfo.amt_wan) || 0);
  const stopP = px > 0 ? Math.round(px * 0.955 * 100) / 100 : 0;
  const dipLo = px > 0 ? Math.round(px * 0.992 * 100) / 100 : 0;
  const dipHi = px > 0 ? Math.round(px * 0.995 * 100) / 100 : 0;
  const sellLo = px > 0 ? Math.round(px * 1.030 * 100) / 100 : 0;
  const sellHi = px > 0 ? Math.round(px * 1.070 * 100) / 100 : 0;
  const ruler = {
    mode: "t0_plan",
    title: `📋 自选即时参考尺（现价 ${px > 0 ? px.toFixed(2) : "--"}）`,
    stage: "⚡ 已秒加自选 · 分时/10日实时就绪",
    cur_px: px, stop_line: stopP, buy_lo: dipLo, buy_hi: dipHi, sell_lo: sellLo, sell_hi: sellHi,
    items: [
      { key: "stop", label: "🔴 参考硬损(-4.5%)", price: stopP, copy: stopP > 0 ? stopP.toFixed(2) : "", tone: "bad" },
      { key: "dip_lo", label: "🟢 温和绿吸(-0.8%)", price: dipLo, copy: dipLo > 0 ? dipLo.toFixed(2) : "", tone: "good" },
      { key: "dip_hi", label: "🟢 标准浅绿(-0.5%)", price: dipHi, copy: dipHi > 0 ? dipHi.toFixed(2) : "", tone: "good" },
      { key: "split", label: "🎯 参考卖半(+3%)", price: sellLo, copy: sellLo > 0 ? sellLo.toFixed(2) : "", tone: "hi" },
    ],
  };
  return {
    code: c, name: nm, group: "手动自选", source: "manual", real_industry: "沪深主板",
    systems: ["MANUAL"], sys1_active: false, sys2_active: false, dual_resonance: false,
    pool_type: "DIAG", need_calc: true,
    price: px, change_pct: chg, mv: mv || null, hsl: hsl, raw_amt_wan: amtW, amt_wan: amtW,
    lights: 0, focus_score: 0, health_score: 0, rank_score: 0,
    hit_summary: "待云端算图 · 分时/10日已就绪",
    lw_3layer: { has_lw: false, tier: "none" },
    deep_audit: null,
    sys1_card: {
      strategy_id: "sys1_quad", tier_icon: "🩺", tier_cn: "自选体检(待算图)", priority: 8,
      status: "WATCH_DIAG", tone: "wait", allow_buy: false, show_position: false, suggested_pos_pct: 0,
      rank_score: 0, headline: "⚡ 已加入自选 · 点「☁️ 云端算图」出评分与筹码",
      ruler: ruler,
      plain_diag: {
        status_line: `已秒加入自选！实时现价 ${px > 0 ? px.toFixed(2) : "--"}（${chg >= 0 ? "+" : ""}${chg.toFixed(2)}%）。分时图与 10日连续曲线已可直接查看。`,
        money_line: "尚未查老王明暗盘（可随时点上方「⚡ 复验老王」一键抓取）。",
        action_line: "点击下方「☁️ 立即云端算图与深度体检」按钮，即可为该股生成四核/首板双视角评分、300日筹码峰图与完整4联指标图。",
      },
    },
    sys2_card: {
      strategy_id: "sys2_v193", tier_icon: "🩺", tier_cn: "自选体检(待算图)", priority: 9,
      matched: false, score: 0, status: "NO_MATCH", tone: "wait", allow_buy: false, show_position: false, suggested_pos_pct: 0,
      headline: "⚡ 已加入自选 · 点「☁️ 云端算图」出首板/起爆体检",
      ruler: ruler,
      plain_diag: {
        status_line: `已秒加入自选！实时现价 ${px > 0 ? px.toFixed(2) : "--"}。`,
        money_line: "尚未查老王明暗盘。",
        action_line: "点击下方「☁️ 立即云端算图与深度体检」按钮即可产出首板与起爆专属4联图。",
      },
    },
  };
}

function mergeLocalCachesIntoState() {
  const tombs = getSoldTombstones();
  const hMap = getLocalHoldMap();
  const lwMap = getLocalLwMap();
  const wMap = getLocalWatchMap();
  const rows = (STATE && Array.isArray(STATE.rows)) ? STATE.rows : [];
  STATE.rows = rows.filter(r => !tombs[String(r.code || "").trim()]);
  const existSet = new Set(STATE.rows.map(r => String(r.code || "").trim()));
  let wDirty = false;
  Object.entries(wMap || {}).forEach(([wc, wObj]) => {
    if (tombs[wc]) { delete wMap[wc]; wDirty = true; return; }
    if (existSet.has(wc)) {
      // 云端已经算好了该股，自动清理本地临时占位
      const cloudR = STATE.rows.find(x => String(x.code || "").trim() === wc);
      if (cloudR && !cloudR.need_calc) { delete wMap[wc]; wDirty = true; }
    } else if (wObj && wObj.code) {
      STATE.rows.unshift(buildInstantWatchRow(wObj.code, wObj.name, wObj));
      existSet.add(wc);
    }
  });
  if (wDirty) saveLocalWatchMap(wMap);
  STATE.rows.forEach(r => {
    const c = String(r.code || "").trim();
    const hc = hMap[c];
    if (hc && hc.cleared) {
      r.hold_cost = null; r.hold_peak = null; r.hold_half_sell_px = null; r.hold_date = null;
    } else if (hc && Number(hc.cost) > 0) {
      r.hold_cost = Number(hc.cost);
      r.hold_peak = Math.max(Number(hc.peak || hc.cost), Number(r.price || 0));
      r.hold_half_sell_px = Number(hc.half || 0) || null;
      r.hold_date = hc.date || r.hold_date;
      if (hc.strategy_id) r.hold_strategy_id = hc.strategy_id;
      if (hc.exit_profile) r.exit_profile = hc.exit_profile;
    }
    const lc = lwMap[c];
    if (lc && (!r.lw_ts || String(lc.ts || "") >= String(r.lw_ts || ""))) {
      r.lw_mingpan = lc.mp; r.lw_anpan = lc.ap; r.lw_ts = lc.ts || r.lw_ts;
      recalcRowAfterLaowangJs(r);
    }
  });
}


function isHolding(r) { return Number(r && r.hold_cost || 0) > 0; }
function isSys1Featured(r) {
  if (!r || !r.sys1_active || isHolding(r)) return false;
  const st = (r.sys1_card && r.sys1_card.status) || "";
  return st !== "REJECT" && st !== "WATCH_DIAG";
}
function isSys2Featured(r) {
  if (!r || !r.sys2_active || isHolding(r)) return false;
  const st = (r.sys2_card && r.sys2_card.status) || "";
  return st !== "REJECT" && st !== "NO_MATCH";
}
function isHubFeatured(r) { return isSys1Featured(r) || isSys2Featured(r); }
function isWatchlistOnly(r) {
  if (!r || isHolding(r) || isHubFeatured(r)) return false;
  return r.source === "manual" || r.source === "smart" || r.group === "一键智选" || (!r.sys1_active && !r.sys2_active);
}
function isDiagStudioRow(r) {
  if (!r) return false;
  const c = String(r.code || "").trim();
  if (DIAG_RECENT_SET.has(c)) return true;
  return isWatchlistOnly(r) || r.source === "manual" || r.source === "smart" || r.group === "一键智选";
}
function getDiagScoreNum(r) {
  if (r && r.diag_6d && r.diag_6d.total != null) return Number(r.diag_6d.total);
  return Number((r && (r.rank_score || r.health_score)) || 0);
}

function getRoomRows(room) {
  const rows = (STATE && Array.isArray(STATE.rows)) ? STATE.rows : [];
  if (room === "hold") {
    const sub = SUB_FILTER.hold;
    if (sub === "holding") return rows.filter(isHolding);
    if (sub === "featured") return rows.filter(isHubFeatured);
    if (sub === "watch") return rows.filter(isWatchlistOnly);
    return rows.filter(r => isHolding(r) || isHubFeatured(r) || isWatchlistOnly(r));
  }
  if (room === "sys1") {
    const base = rows.filter(r => r.sys1_active);
    const sub = SUB_FILTER.sys1;
    if (sub === "t1") return base.filter(r => r.sys1_card && (r.sys1_card.status === "BUY_TRIGGER" || r.sys1_card.status === "T1_WAIT_DIP"));
    if (sub === "t0") return base.filter(r => r.sys1_card && (r.sys1_card.status === "T0_READY" || r.sys1_card.status === "MACRO_LOCK"));
    if (sub === "wait_lw") return base.filter(r => r.sys1_card && r.sys1_card.status === "WAIT_LW");
    if (sub === "reject") return base.filter(r => r.sys1_card && r.sys1_card.status === "REJECT");
    return base;
  }
  const base2 = rows.filter(r => r.sys2_active);
  const sub2 = SUB_FILTER.sys2;
  if (sub2 === "f05") return base2.filter(r => r.sys2_card && r.sys2_card.cond_id === "COND_F05_LOCK");
  if (sub2 === "f01") return base2.filter(r => r.sys2_card && r.sys2_card.cond_id === "COND_F01_VCP");
  if (sub2 === "reject") return base2.filter(r => r.sys2_card && r.sys2_card.status === "REJECT");
  if (room === "sys2") return base2;
  let baseD = rows.filter(isDiagStudioRow);
  const subD = SUB_FILTER.diag || "all";
  if (subD === "good") baseD = baseD.filter(r => getDiagScoreNum(r) >= 70 && !(r.lw_3layer && r.lw_3layer.tier === "red"));
  else if (subD === "mid") baseD = baseD.filter(r => { const s = getDiagScoreNum(r); return s >= 50 && s < 70 && !(r.lw_3layer && r.lw_3layer.tier === "red"); });
  else if (subD === "bad") baseD = baseD.filter(r => getDiagScoreNum(r) < 50 || (r.lw_3layer && r.lw_3layer.tier === "red"));
  else if (subD === "wait_lw") baseD = baseD.filter(r => !(r.lw_3layer && r.lw_3layer.has_lw));
  return baseD.slice().sort((a, b) => {
    const fa = DIAG_RECENT_SET.has(String(a.code).trim()) ? 1 : 0;
    const fb = DIAG_RECENT_SET.has(String(b.code).trim()) ? 1 : 0;
    if (fa !== fb) return fb - fa;
    return getDiagScoreNum(b) - getDiagScoreNum(a);
  });
}

function getEffectivePosPct(r, sys) {
  const card = sys === "sys2" ? (r.sys2_card || {}) : (r.sys1_card || {});
  if (!card.show_position) return 0;
  if (sys === "sys1") {
    const baseP = RISK_MODE === "aggressive" ? Number(card.pos_aggr_pct || card.suggested_pos_pct || 0) : Number(card.pos_cons_pct || card.suggested_pos_pct || 0);
    const lwTier = (r.lw_3layer || {}).tier;
    return (lwTier === "yellow" || String(card.sec_badge || "").includes("孤狼")) ? Math.round(baseP * 0.5) : baseP;
  }
  return Number(card.suggested_pos_pct || 0);
}

function calcSharesLine(r, sys) {
  const pct = getEffectivePosPct(r, sys);
  if (!(pct > 0)) return "";
  const px = Number(r.price || 0);
  const budget = Math.round(USER_CAPITAL * (pct / 100.0));
  const shares = px > 0 ? Math.floor(budget / (px * 100)) * 100 : 0;
  const realAmt = shares > 0 ? Math.round(shares * px) : budget;
  return `${pct}%仓 · ${shares > 0 ? shares.toLocaleString() + "股(" + fmtRmb(realAmt) + ")" : fmtRmb(budget)}`;
}

function selectAllRejectedInRoom(room) {
  const rows = STATE.rows || [];
  let rj = [];
  if (room === "sys1") rj = rows.filter(r => r.sys1_active && r.sys1_card && r.sys1_card.status === "REJECT");
  else if (room === "sys2") rj = rows.filter(r => r.sys2_active && r.sys2_card && r.sys2_card.status === "REJECT");
  else rj = rows.filter(r => !isHolding(r) && ((r.sys1_card && r.sys1_card.status === "REJECT") || (r.sys2_active && r.sys2_card && r.sys2_card.status === "REJECT")));
  if (!rj.length) return showToast("ℹ️ 当前房间没有不合格废票需要勾选", "warn", 2400);
  rj.forEach(r => SELECTED_CODES.add(String(r.code).trim()));
  renderAll();
  showToast(`☑️ 已勾选 <b>${rj.length}</b> 只不合格废票，核对后点上方「🗑️ 删选中」即可一键清理！`, "done", 3800);
}



function getRiskModeLabel(m) {
  const mp = {
    conservative: "🛡️ 稳健3仓·卖7速砍",
    balanced_pair: "🎯 稳健3仓·分引擎配卖",
    aggressive: "🚀 激进2仓·集中火力",
  };
  return mp[m] || mp.conservative;
}

function isTsStaleMinutes(tsStr, limitMin = 60) {
  const s = String(tsStr || "").trim();
  if (!s) return true;
  const now = getBjNow();
  const isTradeTime = (now.dow >= 1 && now.dow <= 5 && now.mins >= 9 * 60 + 30 && now.mins <= 15 * 60 + 5);
  if (!isTradeTime) return false;
  if (s.slice(0, 10) < now.date) return true;
  const m = s.match(/(\d{1,2}):(\d{2})/);
  if (!m) return false;
  const tMins = parseInt(m[1], 10) * 60 + parseInt(m[2], 10);
  return (now.mins - tMins) > limitMin;
}

function updateTopControls() {
  const meta = document.getElementById("metaLine");
  if (meta) {
    const shTxt = STATE.sh_close ? `上证 ${STATE.sh_close}(${STATE.sh_pct || "0"}%)` : "上证 --";
    meta.textContent = `${shTxt} · 云端 ${fmtShortTs(STATE.tech_ts || STATE.update_time) || "--"} · 现价 ${LAST_LIVE_STR}`;
  }
  const staleEl = document.getElementById("staleBadge");
  if (staleEl) {
    const cloudStale = isTsStaleMinutes(STATE.tech_ts || STATE.trade_date, 65);
    staleEl.className = cloudStale ? "stale-badge show" : "stale-badge";
    if (cloudStale) staleEl.textContent = "🟡 云端数据偏旧·点刷新";
  }

  const rows = STATE.rows || [];
  const cHold = rows.filter(isHolding).length;
  const cFeat = rows.filter(isHubFeatured).length;
  const c1 = rows.filter(r => r.sys1_active).length;
  const c2 = rows.filter(r => r.sys2_active).length;
  const cDiag = rows.filter(isDiagStudioRow).length;
  document.getElementById("cntRoomHold").textContent = `${cHold + cFeat}`;
  document.getElementById("cntRoomS1").textContent = String(c1);
  document.getElementById("cntRoomS2").textContent = String(c2);
  const elDiagCnt = document.getElementById("cntRoomDiag");
  if (elDiagCnt) elDiagCnt.textContent = String(cDiag);

  document.getElementById("roomHoldBtn").className = `room-tab r-hold ${ACTIVE_ROOM === "hold" ? "active" : ""}`;
  document.getElementById("roomS1Btn").className = `room-tab r-s1 ${ACTIVE_ROOM === "sys1" ? "active" : ""}`;
  document.getElementById("roomS2Btn").className = `room-tab r-s2 ${ACTIVE_ROOM === "sys2" ? "active" : ""}`;
  const dBtn = document.getElementById("roomDiagBtn");
  if (dBtn) dBtn.className = `room-tab r-diag ${ACTIVE_ROOM === "diag" ? "active" : ""}`;
  const dBox = document.getElementById("diagStudioBox");
  if (dBox) dBox.classList.toggle("show", ACTIVE_ROOM === "diag");

  const tsScr = document.getElementById("tsBtnScreen");
  if (tsScr) {
    const sTs = fmtShortTs(STATE.scan_ts || STATE.tech_ts || STATE.update_time);
    tsScr.textContent = sTs ? `上次 ${sTs}` : "全主板扫描";
  }
  const tsLw = document.getElementById("tsBtnLw");
  if (tsLw) {
    const verCnt = rows.filter(r => r.lw_3layer && r.lw_3layer.has_lw).length;
    let maxLwTs = String(STATE.lw_last_ts || "");
    rows.forEach(r => { if (r.lw_ts && String(r.lw_ts) > maxLwTs) maxLwTs = String(r.lw_ts); });
    const lTs = fmtShortTs(maxLwTs);
    tsLw.textContent = verCnt > 0 ? `${lTs ? lTs + " · " : ""}已验${verCnt}/${rows.length}` : `未验 0/${rows.length}`;
  }
  const tsSync = document.getElementById("tsBtnSync");
  if (tsSync) {
    tsSync.textContent = LAST_SYNC_STR ? `同步 ${LAST_SYNC_STR.slice(0, 5)}` : (LAST_LIVE_STR !== "等待刷新" ? `现价 ${LAST_LIVE_STR.slice(0, 5)}` : "点此同步");
  }
}

function renderTopCockpitCard() {
  const wrap = document.getElementById("topCockpitWrap");
  if (!wrap) return;
  const rows = STATE.rows || [];
  const capW = (USER_CAPITAL / 10000).toFixed(USER_CAPITAL % 10000 === 0 ? 0 : 1);
  const holds = rows.filter(isHolding);
  let usedPct = 0;
  holds.forEach(r => {
    if (r.hold_strategy_id === "sys2_v193") {
      const cid = (r.exit_profile && r.exit_profile.cond_id) || "";
      usedPct += (cid === "COND_F01_VCP" ? 12.5 : 25);
    } else {
      const bp = RISK_MODE === "aggressive" ? Number(r.pos_pct_aggressive || 45) : Number(r.pos_pct_conservative || 35);
      usedPct += (bp > 0 ? bp : 35);
    }
  });
  usedPct = Math.min(100, Math.round(usedPct * 10) / 10);
  const usedRmb = Math.round(USER_CAPITAL * usedPct / 100);
  const availRmb = Math.max(0, USER_CAPITAL - usedRmb);
  const maxSlots = RISK_MODE === "aggressive" ? 2 : 3;
  const leftSlots = Math.max(0, maxSlots - holds.length);

  const g1 = STATE.g3_gate || {};
  const allow1 = g1.allow_open !== false;
  const lock1Short = (g1.lock_reasons && g1.lock_reasons.length) ? g1.lock_reasons[0].replace(/MA3\s*/g, "3日均") : "大盘/时间锁";
  const g2 = STATE.sys2_gate || {};
  const f05Ok = Boolean(g2.f05_gate_ok), f01Ok = Boolean(g2.f01_gate_ok);

  wrap.innerHTML = `
    <div class="cockpit-card">
      <div class="cc-top">
        <div class="cc-left-btns">
          <button type="button" class="cap-trigger" onclick="openCapitalModal()">💰 本金 ${capW}万 <span class="tri">▾</span></button>
          <button type="button" class="mode-trigger" onclick="openCapitalModal()">${esc(getRiskModeLabel(RISK_MODE))} <span class="tri">▾</span></button>
        </div>
        <div class="cc-stats num">
          <span>持仓 <b>${holds.length}</b> 只(${usedPct}%)</span>
          <span style="color:${usedPct >= 80 ? 'var(--up)' : 'var(--down)'};">余 <b>${fmtRmb(availRmb)}</b> · 可开 <b>${leftSlots}</b> 仓</span>
        </div>
      </div>
      <div class="cc-track"><div class="cc-fill ${usedPct >= 80 ? 'warn' : ''}" style="width:${usedPct}%;"></div></div>
      <div class="cc-gates">
        <div class="gate-pill ${allow1 ? 'ok' : 'lock'}" onclick="switchRoom('sys1')">
          <span>🏆 四核波段总闸</span>
          <span>${allow1 ? '🟢 允许开新仓' : '🚫 暂锁(' + esc(lock1Short) + ')'}</span>
        </div>
        <div class="gate-pill ${(f05Ok || f01Ok) ? 'ok' : 'lock'}" onclick="switchRoom('sys2')">
          <span>🔷 首板与起爆总闸</span>
          <span>🐉首板${f05Ok ? '🟢' : '🚫'} ｜ 🌋起爆${f01Ok ? '🟢' : '🚫'}</span>
        </div>
      </div>
    </div>
  `;
}

// 屏幕直显「📋 今日实盘作战清单」专栏（替代原操作清单按钮，支持一键复制与收起）
function buildDailyBriefText() {
  const rows = STATE.rows || [];
  const holds = rows.filter(isHolding);
  const s1Buy = rows.filter(r => r.sys1_active && r.sys1_card && (r.sys1_card.status === "BUY_TRIGGER" || r.sys1_card.status === "T1_WAIT_DIP" || r.sys1_card.status === "T0_READY"));
  const s2Buy = rows.filter(r => r.sys2_active && r.sys2_card && (r.sys2_card.status === "BUY_TRIGGER" || r.sys2_card.status === "T1_WAIT_DIP" || r.sys2_card.status === "T0_READY" || r.sys2_card.status === "T0_TAIL_WATCH"));
  const lines = [`📋 今日实盘作战清单（${STATE.trade_date || getBjNow().date} ｜ 本金 ${fmtRmb(USER_CAPITAL)} ｜ ${getRiskModeLabel(RISK_MODE)}）`, ""];
  lines.push("【一、当前持仓盯卖】");
  if (!holds.length) lines.push("• 暂无持仓");
  holds.forEach(r => {
    const viewS = r.hold_strategy_id === "sys2_v193" ? "sys2" : "sys1";
    const card = (viewS === "sys2" ? r.sys2_card : r.sys1_card) || {};
    const pnl = Number(r.hold_cost) > 0 ? ((Number(r.price) - Number(r.hold_cost)) / Number(r.hold_cost) * 100).toFixed(1) : "0.0";
    lines.push(`• ${r.name}(${r.code}) 成本${Number(r.hold_cost).toFixed(2)} 现${Number(r.price).toFixed(2)}(${pnl >= 0 ? '+' : ''}${pnl}%) → ${card.headline || ""}`);
  });
  lines.push("", "【二、🏆 四核波段待买预案】");
  if (!s1Buy.length) lines.push("• 暂无合规买点（受大盘总闸或待验资约束）");
  s1Buy.forEach(r => lines.push(`• ${r.name}(${r.code}) ${r.sys1_card.headline} ｜ ${calcSharesLine(r, "sys1")}`));
  lines.push("", "【三、🔷 首板与起爆待买预案】");
  if (!s2Buy.length) lines.push("• 暂无合规买点");
  s2Buy.forEach(r => lines.push(`• ${r.name}(${r.code}) ${r.sys2_card.headline} ｜ ${calcSharesLine(r, "sys2")}`));
  return lines.join("\n");
}
function copyDailyBrief() { copyText(buildDailyBriefText(), "今日实盘作战清单"); }
function toggleBriefOpen() { BRIEF_OPEN = !BRIEF_OPEN; renderDailyBriefPanel(); }

function renderDailyBriefPanel() {
  const wrap = document.getElementById("dailyBriefWrap");
  if (!wrap) return;
  const rows = STATE.rows || [];
  const holds = rows.filter(isHolding);
  const s1Buy = rows.filter(r => r.sys1_active && r.sys1_card && (r.sys1_card.status === "BUY_TRIGGER" || r.sys1_card.status === "T1_WAIT_DIP" || r.sys1_card.status === "T0_READY"));
  const s2Buy = rows.filter(r => r.sys2_active && r.sys2_card && (r.sys2_card.status === "BUY_TRIGGER" || r.sys2_card.status === "T1_WAIT_DIP" || r.sys2_card.status === "T0_READY" || r.sys2_card.status === "T0_TAIL_WATCH"));
  const totalPlans = holds.length + s1Buy.length + s2Buy.length;

  const holdLines = holds.length
    ? holds.map(r => {
        const vs = r.hold_strategy_id === "sys2_v193" ? "sys2" : "sys1";
        const pnl = Number(r.hold_cost) > 0 ? ((Number(r.price) - Number(r.hold_cost)) / Number(r.hold_cost) * 100) : 0;
        const ru = ((vs === "sys2" ? r.sys2_card : r.sys1_card) || {}).ruler || {};
        return `<div class="bp-line" onclick="openStockDetail('${esc(r.code)}','${vs}')"><span><b>${esc(r.name)}</b> <span class="${pnl >= 0 ? 'up' : 'down'}">${pnl >= 0 ? '+' : ''}${pnl.toFixed(1)}%</span></span><span>损 ${Number(ru.stop_line || 0).toFixed(2)}</span></div>`;
      }).join("")
    : `<div class="bp-empty">空仓待机 · 严守双总闸不盲目开仓</div>`;

  const s1Lines = s1Buy.length
    ? s1Buy.map(r => {
        const ru = (r.sys1_card && r.sys1_card.ruler) || {};
        return `<div class="bp-line" onclick="openStockDetail('${esc(r.code)}','sys1')"><span><b>${esc(r.name)}</b> 吸 ${Number(ru.buy_lo || 0).toFixed(2)}~${Number(ru.buy_hi || 0).toFixed(2)}</span><span style="color:var(--down);">${esc(calcSharesLine(r, "sys1").split("·")[0] || "")}</span></div>`;
      }).join("")
    : `<div class="bp-empty">暂无合规可买（大盘暂锁或待老王过关）</div>`;

  const s2Lines = s2Buy.length
    ? s2Buy.map(r => {
        const ru = (r.sys2_card && r.sys2_card.ruler) || {};
        return `<div class="bp-line" onclick="openStockDetail('${esc(r.code)}','sys2')"><span><b>${esc(r.name)}</b> 吸 ${Number(ru.buy_lo || 0).toFixed(2)}~${Number(ru.buy_hi || 0).toFixed(2)}</span><span style="color:var(--gold);">${esc(calcSharesLine(r, "sys2").split("·")[0] || "")}</span></div>`;
      }).join("")
    : `<div class="bp-empty">暂无合规可买（大盘暂锁或待选股）</div>`;

  wrap.innerHTML = `
    <div class="bp-hd">
      <div class="bp-title" onclick="toggleBriefOpen()">
        <span>📋 今日实盘作战清单</span>
        <span class="bp-sum num">持仓 ${holds.length} · 四核待买 ${s1Buy.length} · 首板待买 ${s2Buy.length}</span>
      </div>
      <div class="bp-acts" data-html2canvas-ignore="true">
        <button type="button" class="bp-mini-btn" onclick="copyDailyBrief()">📋 复制全文</button>
        <button type="button" class="bp-mini-btn" onclick="toggleBriefOpen()">${BRIEF_OPEN ? "收起 ▲" : "展开 ▼"}</button>
      </div>
    </div>
    ${BRIEF_OPEN ? `
      <div class="bp-body">
        <div class="bp-col"><div class="bp-col-t"><span>💼 持仓盯卖</span><span>${holds.length}只</span></div>${holdLines}</div>
        <div class="bp-col"><div class="bp-col-t"><span>🏆 四核待买</span><span>${s1Buy.length}只</span></div>${s1Lines}</div>
        <div class="bp-col"><div class="bp-col-t"><span>🔷 首板/起爆待买</span><span>${s2Buy.length}只</span></div>${s2Lines}</div>
      </div>
    ` : (totalPlans === 0 ? "" : `<div style="margin-top:5px;font-size:11.2px;color:var(--txt-3);cursor:pointer;" onclick="toggleBriefOpen()">今日共有 ${totalPlans} 条待执行作战项，点击展开查看明细 ▾</div>`)}
  `;
}

function renderAlertRadarStrip() {
  const el = document.getElementById("radarStrip");
  if (!el) return;
  const rows = STATE.rows || [];
  const alerts = [];
  rows.forEach(r => {
    const c = String(r.code || "").trim();
    const px = Number(r.price || 0);
    if (isHolding(r) && px > 0) {
      const hc = Number(r.hold_cost || 0);
      const pnl = (px - hc) / hc * 100.0;
      const half = Number(r.hold_half_sell_px || 0);
      const isS2 = r.hold_strategy_id === "sys2_v193";
      const cid = (r.exit_profile && r.exit_profile.cond_id) || "";
      const hardLine = (isS2 && cid === "COND_F05_LOCK") ? -5.2 : ((isS2 && cid === "COND_F01_VCP") ? -6.5 : -4.5);
      if (pnl <= hardLine) alerts.push({ cls: "stop", code: c, sys: isS2 ? "sys2" : "sys1", txt: `🔴 ${r.name} 触硬损(${pnl.toFixed(1)}%)` });
      else if (!isS2 && half <= 0 && pnl >= 3.0) alerts.push({ cls: "buy", code: c, sys: "sys1", txt: `🎯 ${r.name} 达+3%卖半(${pnl.toFixed(1)}%)` });
      else if (half > 0 && pnl <= 0.3) alerts.push({ cls: "stop", code: c, sys: "sys1", txt: `🛡️ ${r.name} 回踩保本线` });
      else if (isS2 && cid === "COND_F05_LOCK" && pnl >= 4.5) alerts.push({ cls: "buy", code: c, sys: "sys2", txt: `🎯 ${r.name} 冲+4.5%锁垫` });
      else if (r.lw_3layer && r.lw_3layer.tier === "red") alerts.push({ cls: "stop", code: c, sys: isS2 ? "sys2" : "sys1", txt: `⚠️ ${r.name} 老王暗盘出逃` });
    } else if (!isHolding(r)) {
      if (r.sys1_active && r.sys1_card && r.sys1_card.status === "BUY_TRIGGER") {
        alerts.push({ cls: "buy", code: c, sys: "sys1", txt: `🟢 ${r.name} 四核买点触发` });
      } else if (r.sys2_active && r.sys2_card && r.sys2_card.status === "BUY_TRIGGER") {
        alerts.push({ cls: "buy", code: c, sys: "sys2", txt: `🐉 ${r.name} 首板/起爆买点触发` });
      }
    }
  });
  if (!alerts.length) { el.className = "radar-strip"; el.innerHTML = ""; return; }
  el.className = "radar-strip show";
  el.innerHTML = `
    <div class="radar-hd">🚨 重点交易异动提醒（${alerts.length}项 · 点卡片直达处理）</div>
    <div class="radar-items">${alerts.slice(0, 6).map(a => `<button type="button" class="radar-chip ${a.cls}" onclick="openStockDetail('${esc(a.code)}','${a.sys}')">${esc(a.txt)}</button>`).join("")}</div>
  `;
}

// 仅渲染紧贴在「实战总台 | 四核波段 | 首板与起爆」下方的极简筛选条（总台零隔层直接贴近好股！）
function renderRoomSubHeader() {
  const wrap = document.getElementById("roomSubWrap");
  if (!wrap) return;
  const rows = STATE.rows || [];

  if (ACTIVE_ROOM === "hold") {
    const holds = rows.filter(isHolding);
    const feats = rows.filter(isHubFeatured);
    const watches = rows.filter(isWatchlistOnly);
    wrap.innerHTML = `
      <div class="sub-tabs" data-html2canvas-ignore="true">
        <button class="stab ${SUB_FILTER.hold === 'all' ? 'active' : ''}" onclick="setSubFilter('hold','all')">全景 (${holds.length + feats.length + watches.length})</button>
        <button class="stab ${SUB_FILTER.hold === 'holding' ? 'active' : ''}" onclick="setSubFilter('hold','holding')">💼 持仓 (${holds.length})</button>
        <button class="stab ${SUB_FILTER.hold === 'featured' ? 'active' : ''}" onclick="setSubFilter('hold','featured')">⭐ 精选 (${feats.length})</button>
        <button class="stab ${SUB_FILTER.hold === 'watch' ? 'active' : ''}" onclick="setSubFilter('hold','watch')">🩺 诊股 (${watches.length})</button>
        <button class="stab sel-rj" onclick="selectAllRejectedInRoom('hold')">☑️ 全选不合格</button>
        <button class="batch-del-inline js-batch-del-btn" onclick="openBatchDeleteModal()">🗑️ 删选中</button>
      </div>
    `;
    return;
  }

  if (ACTIVE_ROOM === "diag") {
    const dRows = rows.filter(isDiagStudioRow);
    const cGood = dRows.filter(r => getDiagScoreNum(r) >= 70 && !(r.lw_3layer && r.lw_3layer.tier === "red")).length;
    const cMid = dRows.filter(r => { const s = getDiagScoreNum(r); return s >= 50 && s < 70 && !(r.lw_3layer && r.lw_3layer.tier === "red"); }).length;
    const cBad = dRows.filter(r => getDiagScoreNum(r) < 50 || (r.lw_3layer && r.lw_3layer.tier === "red")).length;
    const cWL = dRows.filter(r => !(r.lw_3layer && r.lw_3layer.has_lw)).length;
    wrap.innerHTML = `
      <div class="sub-tabs" data-html2canvas-ignore="true">
        <button class="stab ${SUB_FILTER.diag === 'all' ? 'active' : ''}" onclick="setSubFilter('diag','all')">红黑榜 (${dRows.length})</button>
        <button class="stab ${SUB_FILTER.diag === 'good' ? 'active' : ''}" onclick="setSubFilter('diag','good')">🟢 70分+ (${cGood})</button>
        <button class="stab ${SUB_FILTER.diag === 'mid' ? 'active' : ''}" onclick="setSubFilter('diag','mid')">🟡 观察 (${cMid})</button>
        <button class="stab ${SUB_FILTER.diag === 'bad' ? 'active' : ''}" onclick="setSubFilter('diag','bad')">🔴 偏弱 (${cBad})</button>
        <button class="stab ${SUB_FILTER.diag === 'wait_lw' ? 'active' : ''}" onclick="setSubFilter('diag','wait_lw')">⏳ 待验 (${cWL})</button>
        <button class="stab sel-rj" onclick="selectAllRejectedInRoom('diag')">☑️ 全选偏弱</button>
        <button class="batch-del-inline js-batch-del-btn" onclick="openBatchDeleteModal()">🗑️ 删选中</button>
      </div>
    `;
    return;
  }

  if (ACTIVE_ROOM === "sys1") {
    const guideArr = (STATE.plugins && STATE.plugins.sys1 && STATE.plugins.sys1.quick_guide) || [
      "【优先级】👑皇冠·低位启动(首选) ＞ 🔥火焰·底部接力 ≈ 🚀火箭·放量强突 ＞ 💧水滴·缩量回踩。",
      "【买法】仅暖盘+周一~周四+老王真流入；次日09:45后踩-0.5%~-0.8%浅绿区拐头低吸。",
      "【卖法】死守-4.5%硬止损；若买入次日14:50跌超-2%压均价下直接速砍；涨+3%卖半、余半保本冲+7%或第5天清。",
    ];
    const s1Rows = rows.filter(r => r.sys1_active);
    const cT1 = s1Rows.filter(r => r.sys1_card && (r.sys1_card.status === "BUY_TRIGGER" || r.sys1_card.status === "T1_WAIT_DIP")).length;
    const cT0 = s1Rows.filter(r => r.sys1_card && (r.sys1_card.status === "T0_READY" || r.sys1_card.status === "MACRO_LOCK")).length;
    const cWL = s1Rows.filter(r => r.sys1_card && r.sys1_card.status === "WAIT_LW").length;
    const cRj = s1Rows.filter(r => r.sys1_card && r.sys1_card.status === "REJECT").length;

    wrap.innerHTML = `
      <details class="guide-fold">
        <summary><span>📖 四核波段 30 秒大白话口诀</span><span>展开 ▾</span></summary>
        <div class="guide-body">${guideArr.map(x => `<div>• ${esc(x)}</div>`).join("")}</div>
      </details>
      <div class="sub-tabs" data-html2canvas-ignore="true">
        <button class="stab ${SUB_FILTER.sys1 === 'all' ? 'active' : ''}" onclick="setSubFilter('sys1','all')">全部 (${s1Rows.length})</button>
        <button class="stab ${SUB_FILTER.sys1 === 't1' ? 'active' : ''}" onclick="setSubFilter('sys1','t1')">🎯 可买 (${cT1})</button>
        <button class="stab ${SUB_FILTER.sys1 === 't0' ? 'active' : ''}" onclick="setSubFilter('sys1','t0')">📋 新选 (${cT0})</button>
        <button class="stab ${SUB_FILTER.sys1 === 'wait_lw' ? 'active' : ''}" onclick="setSubFilter('sys1','wait_lw')">⏳ 待验 (${cWL})</button>
        <button class="stab ${SUB_FILTER.sys1 === 'reject' ? 'active' : ''}" onclick="setSubFilter('sys1','reject')">❌ 废票 (${cRj})</button>
        <button class="stab sel-rj" onclick="selectAllRejectedInRoom('sys1')">☑️ 全选不合格${cRj > 0 ? '(' + cRj + ')' : ''}</button>
        <button class="batch-del-inline js-batch-del-btn" onclick="openBatchDeleteModal()">🗑️ 删选中</button>
      </div>
    `;
    return;
  }

  const guide2 = (STATE.plugins && STATE.plugins.sys2 && STATE.plugins.sys2.quick_guide) || [
    "【定位与仓位】🐉游龙·锁筹真龙首板为主仓(2槽×25%，≥50亿优先)；🌋火山·底部蓄势起爆为轻仓波段(2槽×12.5%)。",
    "【买法】🐉锁筹首板次日09:30~10:00水下-1.5%~-3.2%企稳低吸(砸穿-3.5%作废)；🌋底部起爆当日尾盘14:35~14:55稳均价买。",
    "【卖法】🐉首板硬线-5.2%、达+4.5%锁+3%利润垫、2天快周转；🌋底部起爆硬线-6.5%、盈超+5%破10日均线走(最长20天)。",
  ];
  const s2Rows = rows.filter(r => r.sys2_active);
  const cF05 = s2Rows.filter(r => r.sys2_card && r.sys2_card.cond_id === "COND_F05_LOCK").length;
  const cF01 = s2Rows.filter(r => r.sys2_card && r.sys2_card.cond_id === "COND_F01_VCP").length;
  const cR2 = s2Rows.filter(r => r.sys2_card && r.sys2_card.status === "REJECT").length;

  wrap.innerHTML = `
    <details class="guide-fold">
      <summary><span>📖 首板与起爆 30 秒大白话口诀</span><span>展开 ▾</span></summary>
      <div class="guide-body">${guide2.map(x => `<div>• ${esc(x)}</div>`).join("")}</div>
    </details>
    <div class="sub-tabs" data-html2canvas-ignore="true">
      <button class="stab ${SUB_FILTER.sys2 === 'all' ? 'active' : ''}" onclick="setSubFilter('sys2','all')">全部 (${s2Rows.length})</button>
      <button class="stab ${SUB_FILTER.sys2 === 'f05' ? 'active' : ''}" onclick="setSubFilter('sys2','f05')">🐉 锁筹首板 (${cF05})</button>
      <button class="stab ${SUB_FILTER.sys2 === 'f01' ? 'active' : ''}" onclick="setSubFilter('sys2','f01')">🌋 底部起爆 (${cF01})</button>
      <button class="stab ${SUB_FILTER.sys2 === 'reject' ? 'active' : ''}" onclick="setSubFilter('sys2','reject')">❌ 否决 (${cR2})</button>
      <button class="stab sel-rj" onclick="selectAllRejectedInRoom('sys2')">☑️ 全选不合格${cR2 > 0 ? '(' + cR2 + ')' : ''}</button>
      <button class="batch-del-inline js-batch-del-btn" onclick="openBatchDeleteModal()">🗑️ 删选中</button>
    </div>
  `;
}

function goToDiagStudio() {
  ACTIVE_ROOM = "diag";
  renderAll();
  const box = document.getElementById("diagStudioBox");
  if (box) { try { box.scrollIntoView({ behavior: "smooth", block: "start" }); } catch (_) {} }
  hydrateMissingDiagRowsSilent();
}
function switchRoom(rm) {
  ACTIVE_ROOM = rm;
  renderAll();
  if (rm === "diag") hydrateMissingDiagRowsSilent();
}
function setSubFilter(rm, sub) { SUB_FILTER[rm] = sub; renderAll(); }
function toggleHubWatchFold() { HUB_WATCH_OPEN = !HUB_WATCH_OPEN; renderTable(); }

function openFromList(code, viewSys) {
  const curList = getRoomRows(ACTIVE_ROOM).map(x => String(x.code || "").trim()).filter(Boolean);
  DETAIL_NAV_CODES = curList.includes(String(code).trim()) ? curList : [String(code).trim()];
  openStockDetail(code, viewSys, { forceDiagMode: ACTIVE_ROOM === "diag" });
}

function _extractRowMeta(r, forcedSys) {
  const c = String(r.code || "").trim();
  const isDiagRoom = ACTIVE_ROOM === "diag";
  const viewSys = forcedSys || ((ACTIVE_ROOM === "sys2") ? "sys2" : ((ACTIVE_ROOM === "hold" && (r.hold_strategy_id === "sys2_v193" || (isSys2Featured(r) && !isSys1Featured(r)))) ? "sys2" : "sys1"));
  const card = (viewSys === "sys2" ? r.sys2_card : r.sys1_card) || {};
  const lw3 = r.lw_3layer || {};
  const da = r.deep_audit || null;
  const px = Number(r.price || 0);
  const chg = Number(r.change_pct || 0);
  const isH = isHolding(r);
  const hc = Number(r.hold_cost || 0);
  const pnl = (isH && hc > 0 && px > 0) ? ((px - hc) / hc * 100.0) : null;
  const isCore1 = ["LOW_QI", "TU_6L", "DI_TO_QI", "XI_4L"].includes(String(r.pool_type || ""));

  let scBadge = "";
  if (isH && pnl !== null) {
    scBadge = `<span class="sc-badge num ${pnl >= 0 ? 'pnl-up' : 'pnl-dn'}" data-live-pnl="${esc(c)}">${pnl >= 0 ? '+' : ''}${pnl.toFixed(1)}%</span>`;
  } else if (viewSys === "sys2") {
    const s2sc = Math.round(Number(card.score || 0));
    scBadge = `<span class="sc-badge num ${s2sc >= 85 && card.status !== 'REJECT' ? 'hi' : (card.status === 'REJECT' ? 'bad' : 'obs')}">${s2sc || '-'}</span>`;
  } else if (isWatchlistOnly(r) && r.diag_6d && r.diag_6d.total != null) {
    const d6 = r.diag_6d;
    scBadge = `<span class="sc-badge num diag6-${esc(d6.tone || 'wait')}">诊${d6.total}</span>`;
  } else {
    const rk = Number(card.rank_score ?? r.rank_score ?? 0);
    const bCls = card.status === "REJECT" ? "bad" : (isCore1 ? (rk >= 78 ? "hi" : "") : (r.pool_type === "DIAG" ? "diag" : "obs"));
    scBadge = `<span class="sc-badge num ${bCls}">${rk}</span>`;
  }

  const tags = [];
  if (r.dual_resonance) tags.push(`<span class="chip dual">🔥双系统共振</span>`);
  if (isH) {
    const ruleShort = (r.exit_profile && r.exit_profile.rule_cn)
      ? r.exit_profile.rule_cn.split("·")[0]
      : (r.hold_strategy_id === "sys2_v193" ? "首板/起爆持仓" : "四核·5天持仓");
    tags.push(`<span class="chip blue">💼${esc(ruleShort)}</span>`);
  } else {
    const tIcon = card.tier_icon || "";
    const tCn = card.tier_cn || (viewSys === "sys2" ? "首板与起爆" : "自选体检");
    const sysPrefix = (ACTIVE_ROOM === "hold" && isHubFeatured(r)) ? (viewSys === "sys2" ? "🔷" : "🏆") : "";
    tags.push(`<span class="chip ${viewSys === 'sys2' ? 'teal' : (isCore1 ? 'gold' : 'gray')}">${esc(sysPrefix + tIcon + tCn)}</span>`);
    if (viewSys === "sys1" && r.sys2_active && r.sys2_card && r.sys2_card.status !== "REJECT") {
      tags.push(`<span class="chip teal">🔷命中${esc(r.sys2_card.tier_cn || "首板/起爆")}</span>`);
    }
  }
  if (viewSys === "sys1" && card.sec_badge) {
    tags.push(`<span class="chip ${card.sec_badge.includes('共振') ? 'green' : 'red'}">${esc(card.sec_badge)}</span>`);
  }
  if (r.real_industry) tags.push(`<span class="chip gray">${esc(r.real_industry)}</span>`);

  const sigDesc = viewSys === "sys2"
    ? (card.style_cn || (card.matched ? "独立双条件命中" : "自选双视角体检"))
    : (r.hit_summary || `${r.lights || 0}灯亮`);
  const tone = card.tone || "wait";
  const rowCls = isH ? "row-hold" : (tone === "buy" ? "row-buy" : (tone === "stop" ? "row-stop" : (tone === "warn" ? "row-warn" : "row-wait")));
  const posLine = (!isH && card.show_position) ? `<div class="pos-calc-line">${esc(calcSharesLine(r, viewSys))}</div>` : "";
  const daMini = da
    ? `<div style="font-size:10.4px;color:var(--txt-3);margin-top:2px;">${esc(da.pull_grade.split("·")[0])} · 压顶<b style="color:var(--txt-2);">${da.ov_2_12_pct}%</b> · 盈亏比<b style="color:var(--txt-2);">${da.rr_space}:1</b></div>`
    : (card.ruler ? `<div style="font-size:10.5px;color:var(--txt-3);margin-top:2px;">止损 <b class="up">${Number(card.ruler.stop_line || 0).toFixed(2)}</b> ｜ 目标 <b class="down">${Number(card.ruler.sell_lo || 0).toFixed(2)}</b></div>` : "");

  const lwTsFmt = fmtShortTs(r.lw_ts);
  const lwStale = lw3.has_lw && isTsStaleMinutes(r.lw_ts, 60);
  const lwTsTag = lw3.has_lw
    ? `<span class="lw-ts-pill ${lwStale ? 'stale' : ''}">🕒 ${esc(lwTsFmt || "已验")}${lwStale ? "·待复验" : "验"}</span>`
    : `<span class="lw-ts-pill miss">⏳ 未验老王</span>`;

  return { c, viewSys, card, lw3, px, chg, isH, scBadge, tags, sigDesc, tone, rowCls, posLine, daMini, lwTsTag };
}

function buildStockRowHtml(r, forcedSys) {
  const m = _extractRowMeta(r, forcedSys);
  const lwHtml = m.lw3.has_lw
    ? `<div class="lw-col num">明 ${esc(fmtWan(m.lw3.mp_wan))}<br>暗 <b style="color:var(--txt-1);">${esc(fmtWan(m.lw3.ap_wan))}</b><br>${m.lwTsTag}<br><span style="font-size:10px;color:var(--txt-3);">${esc(m.lw3.short_badge || m.lw3.day_badge || "")}</span></div>`
    : `<div class="lw-col">${m.lwTsTag}<br><span style="font-size:10px;color:var(--txt-3);">点顶栏⚡一键更新</span></div>`;
  return `
    <tr class="${m.rowCls}">
      <td>
        <div class="stk-cell">
          <input type="checkbox" class="stk-chk row-chk" ${SELECTED_CODES.has(m.c) ? 'checked' : ''} onchange="toggleRowSelect('${esc(m.c)}',this.checked)">
          <div class="stk-info" onclick="openFromList('${esc(m.c)}','${m.viewSys}')">
            <div class="stk-r1">${m.scBadge}<span class="stk-name">${esc(r.name)}</span></div>
            <div class="stk-sub num">${esc(m.c)} · ${r.mv ? Math.round(r.mv) + '亿' : ''} · 换${r.hsl != null ? Number(r.hsl).toFixed(1) + '%' : '-'}</div>
            <div class="stk-tags">${m.tags.join("")}</div>
          </div>
        </div>
      </td>
      <td class="num" style="cursor:pointer;" onclick="openFromList('${esc(m.c)}','${m.viewSys}')">
        <div style="font-size:10.8px;color:var(--txt-3);font-weight:700;margin-bottom:2px;">${esc(m.sigDesc)}</div>
        <span style="font-size:14.2px;font-weight:900;color:var(--txt-1);" data-live-px="${esc(m.c)}">${m.px.toFixed(2)}</span>
        <span class="${m.chg >= 0 ? 'up' : 'down'}" style="margin-left:3px;font-size:11.6px;" data-live-chg="${esc(m.c)}">${m.chg >= 0 ? '+' : ''}${m.chg.toFixed(2)}%</span>
      </td>
      <td style="cursor:pointer;white-space:normal;min-width:190px;text-align:left;" onclick="openFromList('${esc(m.c)}','${m.viewSys}')">
        <div class="verdict-pill ${esc(m.tone)}">${esc(m.card.headline || "查看深度体检")}</div>
        ${m.posLine}
        ${m.daMini}
      </td>
      <td>${lwHtml}</td>
      <td class="act-td">
        <div class="act-grid">
          <button class="btn-mini ${r.need_calc ? 'bm-calc' : 'bm-chart'}" onclick="openFromList('${esc(m.c)}','${m.viewSys}')">${r.need_calc ? '☁️ 算图' : '📊 体检'}</button>
          <button class="btn-mini bm-hold ${m.isH ? 'on' : ''}" onclick="openHoldModal('${esc(m.c)}','${m.viewSys}')">${m.isH ? '💼 卖出' : '+ 买入'}</button>
          <button class="btn-mini bm-lw" onclick="goFetchLaowang(['${esc(m.c)}'],'${esc(m.c)}')">⚡ 验资</button>
          <button class="btn-mini bm-del" onclick="openSingleDelete('${esc(m.c)}','${esc(r.name)}')">🗑️ 删</button>
        </div>
      </td>
    </tr>
  `;
}

function buildStockCardHtml(r, forcedSys) {
  const m = _extractRowMeta(r, forcedSys);
  const lwLine = m.lw3.has_lw
    ? `<span class="num">明 ${esc(fmtWan(m.lw3.mp_wan))} · 暗 <b style="color:var(--txt-1);">${esc(fmtWan(m.lw3.ap_wan))}</b></span><span>${m.lwTsTag}</span>`
    : `<span>${m.lwTsTag}</span><span style="color:var(--txt-3);">${esc(m.sigDesc)}</span>`;
  return `
    <div class="stk-card ${m.rowCls}">
      <div class="sc-top">
        <div class="stk-cell" style="flex:1;min-width:0;">
          <input type="checkbox" class="stk-chk row-chk" ${SELECTED_CODES.has(m.c) ? 'checked' : ''} onchange="toggleRowSelect('${esc(m.c)}',this.checked)">
          <div class="stk-info" onclick="openFromList('${esc(m.c)}','${m.viewSys}')">
            <div class="stk-r1">${m.scBadge}<span class="stk-name">${esc(r.name)}</span></div>
            <div class="stk-sub num">${esc(m.c)} · ${r.mv ? Math.round(r.mv) + '亿' : ''} · 换${r.hsl != null ? Number(r.hsl).toFixed(1) + '%' : '-'}</div>
            <div class="stk-tags">${m.tags.join("")}</div>
          </div>
        </div>
        <div class="sc-px-box num" onclick="openFromList('${esc(m.c)}','${m.viewSys}')">
          <div class="sc-px" data-live-px="${esc(m.c)}">${m.px.toFixed(2)}</div>
          <div class="sc-chg ${m.chg >= 0 ? 'up' : 'down'}" data-live-chg="${esc(m.c)}">${m.chg >= 0 ? '+' : ''}${m.chg.toFixed(2)}%</div>
        </div>
      </div>
      <div class="sc-mid" onclick="openFromList('${esc(m.c)}','${m.viewSys}')">
        <div class="verdict-pill ${esc(m.tone)}">${esc(m.card.headline || "查看深度体检")}</div>
        ${m.posLine}
        ${m.daMini}
      </div>
      <div class="sc-lw-row">${lwLine}</div>
      <div class="sc-acts">
        <button class="btn-mini ${r.need_calc ? 'bm-calc' : 'bm-chart'}" onclick="openFromList('${esc(m.c)}','${m.viewSys}')">${r.need_calc ? '☁️ 算图' : '📊 体检'}</button>
        <button class="btn-mini bm-hold ${m.isH ? 'on' : ''}" onclick="openHoldModal('${esc(m.c)}','${m.viewSys}')">${m.isH ? '💼 卖出' : '+ 买入'}</button>
        <button class="btn-mini bm-lw" onclick="goFetchLaowang(['${esc(m.c)}'],'${esc(m.c)}')">⚡ 验资</button>
        <button class="btn-mini bm-del" onclick="openSingleDelete('${esc(m.c)}','${esc(r.name)}')">🗑️ 删</button>
      </div>
    </div>
  `;
}

function _renderStockCollection(list, forcedSysFn, emptyMsg, isStandalone = false) {
  if (!list.length) {
    return `<div class="${isStandalone ? 'table-box' : 'hub-table-wrap'}" style="padding:18px;text-align:center;color:var(--txt-3);font-size:12.2px;">${emptyMsg}</div>`;
  }
  if (IS_COMPACT_VIEW) {
    const cards = list.map(r => buildStockCardHtml(r, typeof forcedSysFn === "function" ? forcedSysFn(r) : forcedSysFn)).join("");
    return `<div class="card-flow-wrap ${isStandalone ? 'standalone' : ''}">${cards}</div>`;
  }
  const rowsHtml = list.map(r => buildStockRowHtml(r, typeof forcedSysFn === "function" ? forcedSysFn(r) : forcedSysFn)).join("");
  return `
    <div class="${isStandalone ? 'table-box' : 'hub-table-wrap'}">
      <table>
        <thead>
          <tr>
            <th>
              <div class="stk-cell">
                ${isStandalone ? '<input type="checkbox" class="stk-chk" id="chkAll" onchange="toggleSelectAll(this.checked)">' : ''}
                <span>分数 · 股票与级别</span>
              </div>
            </th>
            <th>信号 / 现价</th>
            <th style="text-align:left;">独立裁决 / 筹码压撑</th>
            <th>老王明暗盘</th>
            <th class="act-td">操作</th>
          </tr>
        </thead>
        <tbody>${rowsHtml}</tbody>
      </table>
    </div>
  `;
}

function renderTable() {
  IS_COMPACT_VIEW = window.innerWidth < 680;
  const hubWrap = document.getElementById("hubSectionsWrap");
  const singleWrap = document.getElementById("singleTableWrap");

  if (ACTIVE_ROOM === "hold" && SUB_FILTER.hold === "all") {
    if (singleWrap) { singleWrap.style.display = "none"; singleWrap.innerHTML = ""; }
    if (hubWrap) {
      hubWrap.style.display = "block";
      const rows = STATE.rows || [];
      const holds = rows.filter(isHolding);
      const feats = rows.filter(isHubFeatured);
      const watches = rows.filter(isWatchlistOnly);

      const holdBlock = holds.length
        ? `<div class="hub-sec-bar hold"><span>💼 一、我的实盘持仓 (${holds.length})</span><span class="hub-sec-sub">独立规则守护 · 卖出彻底移出</span></div>${_renderStockCollection(holds, r => r.hold_strategy_id === "sys2_v193" ? "sys2" : "sys1", "")}`
        : `<div class="hold-empty-slim">💼 <b>实盘持仓 (0)</b> · 在下方精选或策略房点「+买入」即可记入并开启15秒实时闹钟</div>`;

      hubWrap.innerHTML = `
        ${holdBlock}
        <div class="hub-sec-bar">
          <span>⭐ 今日双系统精选好股 (${feats.length})</span>
          <span class="hub-sec-sub">各用各的分 · 各走各的图</span>
        </div>
        ${_renderStockCollection(feats, r => (isSys2Featured(r) && !isSys1Featured(r)) ? "sys2" : "sys1", "今日双系统暂无通过终审的精选好股（可点顶部「🎯 双系统选股」或「⚡ 一键更新」完成验资）")}

        <div class="hub-sec-bar watch ${HUB_WATCH_OPEN ? '' : 'folded'}" onclick="toggleHubWatchFold()">
          <span>🩺 我的自选与诊股 (${watches.length}) · 六维全息百分制(诊XX)</span>
          <span class="hub-sec-sub">${HUB_WATCH_OPEN ? "点击折叠 ▲" : "点击展开 ▼"}</span>
        </div>
        ${HUB_WATCH_OPEN ? _renderStockCollection(watches, "sys1", "暂无手动自选股（点顶部「🩺 诊股/加自选」输入名称或代码即刻秒出图）") : ""}
      `;
    }
    updateSelectUI();
    return;
  }

  if (hubWrap) { hubWrap.style.display = "none"; hubWrap.innerHTML = ""; }
  if (singleWrap) {
    singleWrap.style.display = "block";
    const rows = getRoomRows(ACTIVE_ROOM);
    const emptyHint = ACTIVE_ROOM === "hold"
      ? "当前筛选下暂无股票，可点「全景」查看全部或点顶部「🩺 诊股/加自选」添加。"
      : (ACTIVE_ROOM === "sys1"
        ? "当前筛选下暂无四核波段股票，可点顶部「🎯 双系统选股」扫描全主板。"
        : "当前筛选下暂无首板与起爆股票，可点顶部「🎯 双系统选股」扫描全主板。");
    const sysFn = ACTIVE_ROOM === "sys2" ? "sys2" : (ACTIVE_ROOM === "sys1" ? "sys1" : null);
    singleWrap.innerHTML = _renderStockCollection(rows, sysFn, emptyHint, true);
  }
  updateSelectUI();
}

function renderAll() {
  updateTopControls();
  renderTopCockpitCard();
  renderDailyBriefPanel();
  renderAlertRadarStrip();
  renderRoomSubHeader();
  renderTable();
}
function disposeAllCharts() {
  ACTIVE_CHARTS.forEach(inst => { try { inst.dispose(); } catch (_) {} });
  ACTIVE_CHARTS = [];
  if (INTRADAY_INST) { try { INTRADAY_INST.dispose(); } catch (_) {} INTRADAY_INST = null; }
  if (CHIP_INST) { try { CHIP_INST.dispose(); } catch (_) {} CHIP_INST = null; }
}
function closeDetailModal() {
  MODAL_OPEN_SEQ++;
  OPEN_CODE = "";
  disposeAllCharts();
  document.getElementById("detailModal").classList.remove("show");
}
function closeZoomModal() {
  if (ZOOM_INST) { try { ZOOM_INST.dispose(); } catch (_) {} ZOOM_INST = null; }
  document.getElementById("zoomModal").classList.remove("show");
}
function openScreenModal() {
  if (!requirePat()) return;
  openModal("screenModal");
}
async function submitDualScreen() {
  if (!requirePat()) return;
  const u1 = document.getElementById("chkRunS1").checked;
  const u2 = document.getElementById("chkRunS2").checked;
  const clr = document.getElementById("chkClearOld").checked;
  closeModal("screenModal");
  await triggerCloudWatch("screen_and_watch", { use_sys1: String(u1), use_sys2: String(u2), v19_risk_mode: RISK_MODE, clear_old_auto: String(clr) });
}

function humanizeRulerLabel(rawLabel, key) {
  const s = String(rawLabel || "").trim();
  const k = String(key || "").toLowerCase();
  if (k === "stop" || /损|废|防线/.test(s)) return /砸穿|作废/.test(s) ? "🔴 砸穿作废" : "🔴 跌破认错";
  if (k === "dip_lo" || /温和|水下|深/.test(s)) return /水下/.test(s) ? "🟢 水下低吸" : "🟢 舒服低吸";
  if (k === "dip_hi" || /标准|浅绿|企稳|买/.test(s)) return "🟢 企稳接回";
  if (/强压|压力/.test(s)) return "🧱 头顶强压";
  if (/卖半/.test(s)) return "🎯 冲高卖半";
  if (/锁/.test(s)) return "🎯 冲高锁利";
  if (/止盈|目标/.test(s)) return "🎯 冲高留神";
  return s.replace(/\([^)]*\)/g, "").trim() || "关键价位";
}

function getEffectiveRulerForStock(r, viewSys, isStandaloneDiag) {
  const card = (viewSys === "sys2" ? r.sys2_card : r.sys1_card) || {};
  const base = card.ruler ? JSON.parse(JSON.stringify(card.ruler)) : null;
  const px = Number(r.price || 0);
  const da = r.deep_audit || null;
  if (!base && !(px > 0)) return null;
  const ru = base || {
    title: "实时动态价格条",
    stage: "",
    cur_px: px,
    stop_line: Math.round(px * 0.955 * 100) / 100,
    buy_lo: Math.round(px * 0.985 * 100) / 100,
    buy_hi: Math.round(px * 0.995 * 100) / 100,
    sell_lo: Math.round(px * 1.035 * 100) / 100,
    sell_hi: Math.round(px * 1.07 * 100) / 100,
    items: [],
  };
  ru.cur_px = px || Number(ru.cur_px || 0);
  if (isStandaloneDiag && da && Number(da.first_res_px) > 0) {
    const supV = Number(da.first_sup_px || ru.buy_lo || px * 0.985);
    const stopV = Number(ru.stop_line || Math.round(px * 0.955 * 100) / 100);
    const bLo = Math.round(Math.max(stopV * 1.01, Math.min(supV, px * 0.992)) * 100) / 100;
    const bHi = Math.round(Math.max(bLo, Math.min(px * 0.996, Number(ru.buy_hi || px * 0.995))) * 100) / 100;
    const resV = Number(da.first_res_px);
    ru.stop_line = stopV;
    ru.buy_lo = bLo;
    ru.buy_hi = bHi;
    ru.sell_lo = resV;
    ru.sell_hi = Math.max(resV, Math.round(px * 1.07 * 100) / 100);
    ru.items = [
      { key: "stop", label: "🔴 跌破认错", price: stopV, copy: stopV.toFixed(2), tone: "bad" },
      { key: "dip_lo", label: "🟢 舒服低吸", price: bLo, copy: bLo.toFixed(2), tone: "good" },
      { key: "dip_hi", label: "🟢 企稳接回", price: bHi, copy: bHi.toFixed(2), tone: "good" },
      { key: "res", label: "🧱 头顶强压", price: resV, copy: resV.toFixed(2), tone: "warn" },
    ];
  }
  return ru;
}

function buildPriceRulerHtml(ruler, livePx, rCtx) {
  if (!ruler || !Array.isArray(ruler.items) || !ruler.items.length) return "";
  const px = Number(livePx || ruler.cur_px || 0);
  const stopV = Number(ruler.stop_line || 0);
  const bLo = Number(ruler.buy_lo || stopV);
  const bHi = Number(ruler.buy_hi || bLo);
  const sLo = Number(ruler.sell_lo || bHi);
  const sHi = Number(ruler.sell_hi || sLo);
  const vals = [px, stopV, bLo, bHi, sLo, sHi].filter(v => v > 0);
  if (!vals.length) return "";
  const rawMin = Math.min(...vals), rawMax = Math.max(...vals);
  const span = Math.max(rawMax - rawMin, px * 0.05, 0.05);
  const minP = rawMin - span * 0.12, maxP = rawMax + span * 0.12;
  const toPct = v => Math.max(2, Math.min(98, ((v - minP) / (maxP - minP)) * 100));
  const xStop = toPct(stopV), xBL = toPct(bLo), xBH = toPct(bHi), xSL = toPct(sLo), xSH = toPct(sHi), xCur = toPct(px);

  const isZt = Boolean(rCtx && (rCtx.is_zt || Number(rCtx.change_pct || 0) >= 9.5));
  let plainStage = "";
  if (isZt) plainStage = "🔥 已封涨停 · 今天别追，等明天回踩";
  else if (stopV > 0 && px <= stopV) plainStage = "🔴 已破防守线 · 注意认错避险";
  else if (bLo > 0 && bHi >= bLo && px >= bLo && px <= bHi) plainStage = "🟢 正处于舒服低吸区间内";
  else if (sLo > 0 && px >= sLo) plainStage = "🟠 已到冲高阻力/止盈带，防回落";
  else if (bHi > 0 && px > bHi) plainStage = "⏳ 高于低吸区，耐心等回踩";
  else plainStage = "🔵 处于支撑与买区之间，观察企稳";

  const itemsHtml = ruler.items.map(it => {
    const pVal = Number(it.price || 0);
    const pStr = pVal > 0 ? pVal.toFixed(2) : "-";
    const cnLbl = humanizeRulerLabel(it.label, it.key);
    return `
      <div class="ri-box">
        <div class="ri-k">${esc(cnLbl)}</div>
        <div class="ri-v ${esc(it.tone || 'hi')}">${pStr}</div>
        <button type="button" class="copy-px-btn" onclick="copyText('${esc(it.copy || pStr)}','${esc(cnLbl)}')">📋 复制</button>
      </div>
    `;
  }).join("");

  return `
    <div class="ruler-card">
      <div class="ruler-hd">
        <span>📏 实时动态盯盘价位条（现价 ${px.toFixed(2)} · 15秒自动滑动）</span>
        <span class="ruler-stage">${esc(plainStage)}</span>
      </div>
      <div class="ruler-wrap">
        <div class="ruler-dot-lbl" style="left:${xCur}%;">现 ${px.toFixed(2)}</div>
        <div class="ruler-track">
          <div class="ruler-seg" style="left:0%;width:${xStop}%;background:rgba(239,68,68,0.75);border-radius:999px 0 0 999px;"></div>
          <div class="ruler-seg" style="left:${xStop}%;width:${Math.max(2, xBL - xStop)}%;background:rgba(59,130,246,0.45);"></div>
          <div class="ruler-seg" style="left:${xBL}%;width:${Math.max(3, xBH - xBL)}%;background:rgba(34,197,94,0.85);"></div>
          <div class="ruler-seg" style="left:${xBH}%;width:${Math.max(2, xSL - xBH)}%;background:rgba(59,130,246,0.5);"></div>
          <div class="ruler-seg" style="left:${xSL}%;width:${Math.max(3, xSH - xSL)}%;background:rgba(249,115,22,0.85);"></div>
          <div class="ruler-seg" style="left:${xSH}%;width:${Math.max(0, 100 - xSH)}%;background:rgba(56,189,248,0.55);border-radius:0 999px 999px 0;"></div>
          <div class="ruler-dot" style="left:${xCur}%;"></div>
        </div>
      </div>
      <div class="ruler-items">${itemsHtml}</div>
    </div>
  `;
}

// ==================== V19.5 手机端 1 秒级极速算图引擎（历史日K只拉一次，盘中只拼今日1根！） ====================
function _loadKlineStore() {
  try { return JSON.parse(localStorage.getItem(KEY_KLINE_CACHE) || "{}"); } catch (_) { return {}; }
}
function _saveKlineStore(st) {
  try {
    const keys = Object.keys(st || {});
    if (keys.length > 22) {
      keys.sort((a, b) => Number((st[a] && st[a].ts) || 0) - Number((st[b] && st[b].ts) || 0));
      keys.slice(0, keys.length - 22).forEach(k => delete st[k]);
    }
    localStorage.setItem(KEY_KLINE_CACHE, JSON.stringify(st));
  } catch (_) {}
}

async function _fetchRawDailyKlineFree(code, limit = 240) {
  const c = String(code).trim();
  const sym = getPrefix(c) + c;
  // 1) 优先腾讯前复权日K JSONP（海外与国内手机均极快，约0.3秒）
  const qqBars = await new Promise(resolve => {
    const vName = `_dwlDk_${sym}_${Math.floor(Math.random() * 100000)}`;
    const sc = document.createElement("script");
    let done = false;
    const fin = v => { if (done) return; done = true; clearTimeout(tm); try { delete window[vName]; } catch (_) {} try { sc.remove(); } catch (_) {} resolve(v); };
    const tm = setTimeout(() => fin(null), 4500);
    sc.onload = () => {
      try {
        const node = window[vName] && window[vName].data && window[vName].data[sym];
        const rows = (node && (node.qfqday || node.day)) || [];
        if (rows.length >= 25) {
          const out = rows.map(row => {
            if (!Array.isArray(row) || row.length < 6) return null;
            const d = String(row[0] || "").slice(0, 10);
            const o = parseFloat(row[1]), cl = parseFloat(row[2]), h = parseFloat(row[3]), l = parseFloat(row[4]), v = parseFloat(row[5]);
            return (d && cl > 0) ? [d, o, cl, h, l, v, 0] : null;
          }).filter(Boolean);
          return fin(out);
        }
      } catch (_) {}
      fin(null);
    };
    sc.onerror = () => fin(null);
    sc.src = `https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?_var=${vName}&param=${sym},day,,,${limit},qfq&_=${Date.now()}`;
    document.head.appendChild(sc);
  });
  if (qqBars && qqBars.length >= 25) return qqBars;

  // 2) 备用：东财前复权日K JSONP（附带真实历史换手率）
  const secid = `${getPrefix(c) === "sh" ? "1" : "0"}.${c}`;
  const em = await jsonpReq(
    `https://push2his.eastmoney.com/api/qt/stock/kline/get?secid=${secid}&klt=101&fqt=1&lmt=${limit}&end=20500101&fields1=f1,f2,f3&fields2=f51,f52,f53,f54,f55,f56,f61`,
    "cb", 4500
  );
  if (em && em.data && Array.isArray(em.data.klines) && em.data.klines.length >= 25) {
    const out = em.data.klines.map(ln => {
      const p = String(ln || "").split(",");
      if (p.length < 7) return null;
      const d = p[0].slice(0, 10);
      const o = parseFloat(p[1]), cl = parseFloat(p[2]), h = parseFloat(p[3]), l = parseFloat(p[4]), v = parseFloat(p[5]), tr = parseFloat(p[6]) || 0;
      return (d && cl > 0) ? [d, o, cl, h, l, v, tr] : null;
    }).filter(Boolean);
    if (out.length >= 25) return out;
  }
  return null;
}

function _mergeTodayBarIntoHist(histBars, qt, tradeDate) {
  const arr = (histBars || []).map(x => x.slice());
  if (!arr.length || !qt || !(qt.price > 0)) return arr;
  const qd = (qt.date && qt.date.length === 10) ? qt.date : (tradeDate || getBjNow().date);
  const o = qt.open > 0 ? qt.open : qt.price;
  const h = qt.high > 0 ? Math.max(qt.high, qt.price, o) : Math.max(qt.price, o);
  const l = qt.low > 0 ? Math.min(qt.low, qt.price, o) : Math.min(qt.price, o);
  const v = qt.vol > 0 ? qt.vol : (arr[arr.length - 1][5] || 0);
  const tr = qt.hsl > 0 ? qt.hsl : 0;
  const liveRow = [qd, o, qt.price, h, l, v, tr];
  const lastD = arr[arr.length - 1][0];
  if (lastD === qd) arr[arr.length - 1] = liveRow;
  else if (qd > lastD) arr.push(liveRow);
  return arr;
}

async function fetchDailyKlineCached(code, forceHist = false, qtOverride = null) {
  const c = String(code).trim();
  const td = String((STATE && STATE.trade_date) || getBjNow().date);
  let hist = null;

  // 1) 命中内存或本地缓存的 239 天历史K线 -> 零重拉历史！
  if (!forceHist && KLINE_MEM[c] && KLINE_MEM[c].savedDate === td && Array.isArray(KLINE_MEM[c].bars) && KLINE_MEM[c].bars.length >= 25) {
    hist = KLINE_MEM[c].bars;
  } else if (!forceHist) {
    const store = _loadKlineStore();
    if (store[c] && store[c].savedDate === td && Array.isArray(store[c].bars) && store[c].bars.length >= 25) {
      hist = store[c].bars;
      KLINE_MEM[c] = store[c];
    }
  }

  // 2) 并发只拉今日 1 条实时行情（若历史未缓存则同时拉一次历史并永久冻结今日前数据）
  const qtP = (qtOverride && qtOverride.price > 0) ? Promise.resolve(qtOverride) : fetchSingleQtLive(c);
  if (!hist) {
    const raw = await _fetchRawDailyKlineFree(c, 240);
    if (raw && raw.length >= 25) {
      hist = raw;
      const entry = { savedDate: td, ts: Date.now(), bars: raw };
      KLINE_MEM[c] = entry;
      const store = _loadKlineStore();
      store[c] = entry;
      _saveKlineStore(store);
    }
  }
  const qt = await qtP;
  if (!hist || !hist.length) return { bars: null, qt };
  return { bars: _mergeTodayBarIntoHist(hist, qt, td), qt };
}

function _rollingMeanJs(arr, w) {
  const out = new Array(arr.length).fill(null);
  let sum = 0;
  for (let i = 0; i < arr.length; i++) {
    sum += arr[i];
    if (i >= w) sum -= arr[i - w];
    if (i >= w - 1) out[i] = Math.round((sum / w) * 100) / 100;
  }
  return out;
}

// 手机本地 0.03 秒算出：300日120档真实三角衰减筹码峰 + 4段压撑证据链 + 首板起爆4联图 + 全宽日K
function computeLocalFastBundleJs(bars, r) {
  if (!Array.isArray(bars) || bars.length < 25) return null;
  const n = bars.length;
  const dates = bars.map(b => b[0]);
  const O = bars.map(b => b[1]), C = bars.map(b => b[2]), H = bars.map(b => b[3]), L = bars.map(b => b[4]), V = bars.map(b => b[5]), TR = bars.map(b => b[6] || 0);
  const curPx = C[n - 1];
  if (!(curPx > 0)) return null;

  const mvYi = Number((r && r.mv) || 0);
  const avgV20 = V.slice(Math.max(0, n - 20)).reduce((a, b) => a + b, 0) / Math.min(20, n);
  const capEst = mvYi > 0 ? (mvYi * 1e8 / Math.max(curPx, 0.01) / 100.0) : Math.max(avgV20 * 35.0, 1.0);

  // 1) 120 档严格因果三角衰减筹码分布
  const bins = 120;
  let lo = Infinity, hi = -Infinity;
  for (let i = 0; i < n; i++) { if (L[i] < lo) lo = L[i]; if (H[i] > hi) hi = H[i]; }
  lo -= 0.01; hi += 0.01;
  if (hi <= lo + 1e-6) return null;
  const step = (hi - lo) / (bins - 1);
  const grid = new Array(bins);
  for (let b = 0; b < bins; b++) grid[b] = lo + b * step;
  const chips = new Float64Array(bins);

  const winSeries = new Array(n).fill(50.0);
  const ovSeries = new Array(n).fill(15.0);

  for (let i = 0; i < n; i++) {
    const tRaw = TR[i] > 0 ? (TR[i] / 100.0) : (V[i] / Math.max(capEst, 1.0));
    const t = Math.max(0.001, Math.min(0.95, tRaw));
    const keep = 1.0 - t;
    for (let b = 0; b < bins; b++) chips[b] *= keep;

    const li = L[i], hii = H[i], ci = C[i];
    if (hii <= li + 1e-6) {
      const idx = Math.max(0, Math.min(bins - 1, Math.round((ci - lo) / step)));
      chips[idx] += t;
    } else {
      const mid = (O[i] + hii + li + ci) / 4.0;
      const b0 = Math.max(0, Math.floor((li - lo) / step));
      const b1 = Math.min(bins - 1, Math.ceil((hii - lo) / step));
      let wSum = 0;
      const ws = [];
      for (let b = b0; b <= b1; b++) {
        const g = grid[b];
        if (g < li || g > hii) { ws.push(0); continue; }
        const w = Math.max(0.1, g <= mid ? (g - li) / Math.max(mid - li, 1e-6) : (hii - g) / Math.max(hii - mid, 1e-6));
        ws.push(w); wSum += w;
      }
      if (wSum > 0) {
        for (let b = b0; b <= b1; b++) { if (ws[b - b0] > 0) chips[b] += t * (ws[b - b0] / wSum); }
      } else {
        const idx = Math.max(0, Math.min(bins - 1, Math.round((mid - lo) / step)));
        chips[idx] += t;
      }
    }
    if (i >= n - 75) {
      let tot = 0, wC = 0, ovC = 0;
      for (let b = 0; b < bins; b++) {
        const v = chips[b]; tot += v;
        if (grid[b] <= ci) wC += v;
        if (grid[b] > ci * 1.02 && grid[b] <= ci * 1.12) ovC += v;
      }
      if (tot > 0) {
        winSeries[i] = Math.round((wC / tot * 100.0) * 10) / 10;
        ovSeries[i] = Math.round((ovC / tot * 100.0) * 10) / 10;
      }
    }
  }

  let tot = 0;
  for (let b = 0; b < bins; b++) tot += chips[b];
  if (tot <= 0) return null;
  const probs = new Float64Array(bins);
  const cdf = new Float64Array(bins);
  let acc = 0, winSum = 0, ov212 = 0, ovAll = 0, sup010 = 0;
  for (let b = 0; b < bins; b++) {
    const p = chips[b] / tot;
    probs[b] = p; acc += p; cdf[b] = acc;
    if (grid[b] <= curPx) winSum += p;
    if (grid[b] > curPx * 1.02 && grid[b] <= curPx * 1.12) ov212 += p;
    if (grid[b] > curPx * 1.015) ovAll += p;
    if (grid[b] >= curPx * 0.90 && grid[b] <= curPx * 1.01) sup010 += p;
  }
  const qPx = q => {
    for (let b = 0; b < bins; b++) if (cdf[b] >= q) return Math.round(grid[b] * 100) / 100;
    return Math.round(grid[bins - 1] * 100) / 100;
  };
  const c03 = qPx(0.03), c15 = qPx(0.15), c85 = qPx(0.85), c97 = qPx(0.97);
  const winPct = Math.round(winSum * 1000) / 10;
  const ov212Pct = Math.round(ov212 * 1000) / 10;
  const ovAllPct = Math.round(ovAll * 1000) / 10;
  const sup010Pct = Math.round(sup010 * 1000) / 10;
  const scrVal = Math.round(((c85 - c15) / Math.max(c85 + c15, 0.01) * 100.0) * 10) / 10;

  // 平滑寻峰
  let peakIdx = 0, peakVal = -1, upPeakPx = 0, upMax = -1, dnPeakPx = curPx, dnMax = -1;
  for (let b = 0; b < bins; b++) {
    const sm = (probs[Math.max(0, b - 2)] * 0.15 + probs[Math.max(0, b - 1)] * 0.2 + probs[b] * 0.3 + probs[Math.min(bins - 1, b + 1)] * 0.2 + probs[Math.min(bins - 1, b + 2)] * 0.15);
    if (sm > peakVal) { peakVal = sm; peakIdx = b; }
    if (grid[b] > curPx * 1.02 && sm > upMax) { upMax = sm; upPeakPx = Math.round(grid[b] * 100) / 100; }
    if (grid[b] >= curPx * 0.85 && grid[b] <= curPx * 1.01 && sm > dnMax) { dnMax = sm; dnPeakPx = Math.round(grid[b] * 100) / 100; }
  }
  if (ovAllPct < 8.0) upPeakPx = 0;
  const mainPeakPx = Math.round(grid[peakIdx] * 100) / 100;
  const devPeakPct = Math.round(((curPx - mainPeakPx) / Math.max(mainPeakPx, 0.01) * 100.0) * 10) / 10;

  // 均线与压撑计算
  const ma3 = _rollingMeanJs(C, 3), ma5 = _rollingMeanJs(C, 5), ma6 = _rollingMeanJs(C, 6);
  const ma10 = _rollingMeanJs(C, 10), ma12 = _rollingMeanJs(C, 12), ma20 = _rollingMeanJs(C, 20);
  const ma24 = _rollingMeanJs(C, 24), ma60 = _rollingMeanJs(C, 60);
  const bbi = C.map((_, i) => (ma3[i] && ma6[i] && ma12[i] && ma24[i]) ? Math.round(((ma3[i] + ma6[i] + ma12[i] + ma24[i]) / 4.0) * 100) / 100 : ma20[i]);

  const ma10Now = ma10[n - 1] || curPx, ma20Now = ma20[n - 1] || curPx, ma60Now = ma60[n - 1] || curPx;
  let high20 = 0, high60 = 0, bearHi = 0;
  for (let k = Math.max(0, n - 60); k < n - 1; k++) {
    if (H[k] > high60) high60 = H[k];
    if (k >= n - 20 && H[k] > high20) high20 = H[k];
    if (k >= n - 40 && C[k] < O[k] * 0.97 && V[k] >= avgV20 * 1.6 && H[k] > curPx * 1.02) {
      if (bearHi === 0 || H[k] < bearHi) bearHi = Math.round(H[k] * 100) / 100;
    }
  }
  const resCands = [];
  if (upPeakPx > curPx * 1.015) resCands.push([upPeakPx, "头顶套牢重峰"]);
  if (bearHi > curPx * 1.015) resCands.push([bearHi, "前期放量阴线高点"]);
  if (ma60Now > curPx * 1.015) resCands.push([ma60Now, "60日季线压制"]);
  if (high20 > curPx * 1.02) resCands.push([Math.round(high20 * 100) / 100, "近20日箱体前高"]);
  if (high60 > curPx * 1.025) resCands.push([Math.round(high60 * 100) / 100, "近60日波段前高"]);
  resCands.sort((a, b) => a[0] - b[0]);
  const [firstResPx, firstResSrc] = resCands.length ? resCands[0] : [Math.round(curPx * 1.12 * 100) / 100, "创近期新高(头顶无历史套牢)"];
  const upSpacePct = Math.round(((firstResPx - curPx) / curPx * 100.0) * 10) / 10;

  const ru = (r && r.sys1_card && r.sys1_card.ruler) || {};
  const stopLineV = Number(ru.stop_line || Math.round(curPx * 0.955 * 100) / 100);
  const supCands = [];
  if (dnPeakPx <= curPx * 1.005 && dnPeakPx >= curPx * 0.88) supCands.push([dnPeakPx, "筹码底峰成本"]);
  if (ma10Now <= curPx * 1.005 && ma10Now >= curPx * 0.90) supCands.push([ma10Now, "10日均线"]);
  if (ma20Now <= curPx * 1.005 && ma20Now >= curPx * 0.88) supCands.push([ma20Now, "20日生命线"]);
  supCands.sort((a, b) => b[0] - a[0]);
  const [firstSupPx, firstSupSrc] = supCands.length ? supCands[0] : [stopLineV, "风控硬止损线"];
  const dnRiskPct = Math.round(Math.max((curPx - stopLineV) / curPx * 100.0, 2.5) * 10) / 10;
  const rrSpace = Math.round((upSpacePct / Math.max(dnRiskPct, 1.0)) * 100) / 100;

  // 近10日吸筹量比序列
  const udvSeries = new Array(n).fill(1.0);
  for (let i = 10; i < n; i++) {
    let uS = 0, uC = 0, dS = 0, dC = 0;
    for (let k = i - 9; k <= i; k++) {
      if (C[k] >= C[k - 1]) { uS += V[k]; uC++; } else { dS += V[k]; dC++; }
    }
    const avgU = uC > 0 ? uS / uC : 0;
    const avgD = dC > 0 ? dS / dC : Math.max(avgU * 0.5, 1);
    udvSeries[i] = avgU > 0 ? Math.round((avgU / Math.max(avgD, 1)) * 100) / 100 : 0.6;
  }
  const udv10 = udvSeries[n - 1];

  // 形态与易拉轻重度
  const hasDual = upPeakPx > curPx * 1.04 && ov212Pct >= 18.0 && sup010Pct >= 25.0;
  const chipShape = (scrVal <= 11.5 && ov212Pct <= 12.0 && devPeakPct <= 12.0) ? "低位单峰高度密集"
    : ((scrVal <= 16.0 && ov212Pct <= 16.0 && devPeakPct <= 15.0) ? "主力筹码较集中"
      : (hasDual ? "上下双峰夹击(上方压顶)" : (devPeakPct >= 16.0 ? "偏离主峰高位获利发散" : (ov212Pct >= 22.0 ? "上方套牢筹码压顶" : "筹码中等分散"))));

  let easeSc = 50;
  const evGood = [], evBad = [];
  if (ov212Pct <= 8.0) { easeSc += 20; evGood.push(`头顶+2%~+12%套牢仅${ov212Pct}%（近乎真空无抛压）`); }
  else if (ov212Pct <= 15.0) { easeSc += 10; evGood.push(`头顶+2%~+12%套牢${ov212Pct}%（抛压较轻）`); }
  else if (ov212Pct >= 25.0) { easeSc -= 22; evBad.push(`头顶+2%~+12%压了${ov212Pct}%重套牢盘（一拉就遇解套砸盘）`); }
  else { easeSc -= 8; evBad.push(`头顶+2%~+12%存在${ov212Pct}%套牢阻力`); }

  if (sup010Pct >= 55.0 && scrVal <= 14.0) { easeSc += 12; evGood.push(`脚下-10%~0%堆了${sup010Pct}%锁仓筹码(集中度${scrVal})`); }
  else if (sup010Pct < 25.0) { easeSc -= 10; evBad.push(`脚下筹码支撑偏薄(仅${sup010Pct}%)，跌下来承接弱`); }

  if (udv10 >= 1.25) { easeSc += 10; evGood.push(`近10日阳线吸筹量比${udv10}倍（涨放量跌缩量）`); }
  else if (udv10 < 0.85) { easeSc -= 10; evBad.push(`近10日吸筹量比仅${udv10}倍（下跌放量反弹无量）`); }

  if (rrSpace >= 1.8) { easeSc += 8; evGood.push(`距第一压力位(${firstResPx.toFixed(2)})还有+${upSpacePct}%空间(盈亏比${rrSpace}:1)`); }
  else if (rrSpace < 1.0) { easeSc -= 14; evBad.push(`距第一压力位(${firstResPx.toFixed(2)})仅+${upSpacePct}%，盈亏比仅${rrSpace}:1（空间太窄）`); }

  if (devPeakPct >= 15.0) { easeSc -= 12; evBad.push(`现价已高于主峰成本+${devPeakPct}%，获利盘厚易随时兑现`); }

  const lw = (r && r.lw_3layer) || {};
  const lwTier = String(lw.tier || "none");
  if (lw.has_lw) {
    if (lwTier === "red") { easeSc -= 25; evBad.push("老王明暗盘主力出逃或明拉暗砸，严防诱多"); }
    else if (lwTier === "green") { easeSc += 14; evGood.push(`老王明盘${fmtWan(lw.mp_wan)}/暗盘${fmtWan(lw.ap_wan)}真金承接`); }
  } else {
    evBad.push("尚未查老王明暗盘，主力临盘真假待确认");
  }

  easeSc = Math.max(5, Math.min(98, Math.round(easeSc)));
  const pullGrade = (easeSc >= 72 && lwTier !== "red") ? "🟢 阻力轻·容易拉升" : ((easeSc >= 48 && lwTier !== "red") ? "🟡 阻力适中·看承接" : "🔴 压顶/出逃·拉升困难");
  const pullTone = (easeSc >= 72 && lwTier !== "red") ? "good" : ((easeSc >= 48 && lwTier !== "red") ? "warn" : "bad");

  const devDesc = (devPeakPct >= 0 && devPeakPct <= 8.0) ? `仅高于主峰+${devPeakPct}%（紧贴主力成本安全垫）`
    : (devPeakPct < 0 ? `低于主峰${devPeakPct}%（处于成本下方，上攻需先过主峰）`
      : (devPeakPct >= 14.0 ? `已高于主峰+${devPeakPct}%（获利盘偏厚，追高性价比下降）` : `高于主峰+${devPeakPct}%（处于温和脱离成本区）`));
  const chipText = `【${chipShape}】集中度 ${scrVal}，获利盘 ${Math.round(winPct)}%。70% 核心筹码集中在 ${c15.toFixed(2)}~${c85.toFixed(2)}，主力主峰成本 ${mainPeakPx.toFixed(2)}；现价 ${curPx.toFixed(2)} ${devDesc}。`;
  const pressureText = `上方+2%~+12%套牢盘 ${ov212Pct}%（全上方套牢 ${ovAllPct}%），第一强压在 ${firstResPx.toFixed(2)}（${firstResSrc}，距现价 +${upSpacePct}%）；脚下-10%~0%筹码厚度 ${sup010Pct}%，第一硬支撑 ${firstSupPx.toFixed(2)}（${firstSupSrc}），实测盈亏空间比 ${rrSpace}:1。`;
  const rJoin = [];
  if (evGood.length) rJoin.push("有利依据：" + evGood.slice(0, 3).join("；"));
  if (evBad.length) rJoin.push("阻力/风险：" + evBad.slice(0, 3).join("；"));
  const easeText = `【${pullGrade} · 轻重度${easeSc}分】${rJoin.join(" ｜ ")}。`;

  const bLo = Number(ru.buy_lo || Math.round(Math.max(firstSupPx, curPx * 0.985) * 100) / 100);
  const bHi = Number(ru.buy_hi || Math.round(curPx * 0.995 * 100) / 100);
  let chaseBanPx = Math.round(Math.min(firstResPx * 0.985, mainPeakPx * 1.12) * 100) / 100;
  if (chaseBanPx <= curPx * 1.01) chaseBanPx = Math.round(curPx * 1.03 * 100) / 100;
  const zoneText = (lwTier === "red" || ov212Pct >= 25.0 || rrSpace < 1.0)
    ? `当前不适合买！${lwTier === "red" ? "老王资金亮红灯出逃" : "上方套牢重压且空间不足"}，强买上涨概率偏低；等消化 ${firstResPx.toFixed(2)} 压力且暗盘翻正后再看，破 ${stopLineV.toFixed(2)} 严禁抄底。`
    : `🟢 适合低吸区：${bLo.toFixed(2)}~${bHi.toFixed(2)}（贴近支撑垫且盈亏比最优）；🔴 不适合追高：${chaseBanPx.toFixed(2)} 以上（逼近 ${firstResPx.toFixed(2)} 压力带，追进空间变窄易回落）；破 ${stopLineV.toFixed(2)} 说明底峰失守必须离场。`;

  // 2) 压缩为 24 档横向筹码峰图
  const nBars = 24;
  const vLo = Math.min(c03, curPx * 0.92, stopLineV * 0.98);
  const vHi = Math.max(c97, curPx * 1.10, firstResPx * 1.02);
  const bStep = (vHi - vLo) / nBars;
  const chipBars = [];
  for (let bi = 0; bi < nBars; bi++) {
    const e0 = vLo + bi * bStep, e1 = e0 + bStep;
    let wp = 0;
    for (let b = 0; b < bins; b++) { if (grid[b] >= e0 && (bi < nBars - 1 ? grid[b] < e1 : grid[b] <= e1)) wp += probs[b]; }
    const mp = Math.round(((e0 + e1) / 2.0) * 100) / 100;
    chipBars.push({ px: mp, pct: Math.round(wp * 10000) / 100, kind: mp <= curPx ? "win" : "trap" });
  }

  // 3) 生成最近 75 根「四核波段专属 4 联图（含完整汉字标志 + 共振排雷雷达 + 估算资金流 + 6灯排座矩阵）」
  //    以及完全独立不同的「首板与起爆专属 4 联图（警戒/止损/10日线 + 60日获利盘vs套牢 + 10日吸筹量比 + 量能）」
  const wN = Math.min(75, n), st = n - wN;
  const volWan = V.map(v => Math.round((v / 10000.0) * 100) / 100);
  const mv5 = _rollingMeanJs(volWan, 5), mv20 = _rollingMeanJs(volWan, 20);
  const dSlice = dates.slice(st).map(d => d.slice(5));

  // 计算 EMA12/EMA26/MACD 与布林上下轨（供图2生命线/上下轨、图3缩量压紧、图5第六灯使用）
  const ema = (arr, span) => {
    const out = new Array(arr.length);
    const k = 2.0 / (span + 1.0);
    let prev = arr[0];
    for (let i = 0; i < arr.length; i++) { prev = (i === 0) ? arr[i] : (arr[i] * k + prev * (1 - k)); out[i] = prev; }
    return out;
  };
  const ema12 = ema(C, 12), ema26 = ema(C, 26);
  const dif = C.map((_, i) => ema12[i] - ema26[i]);
  const dea = ema(dif, 9);

  // 日线估算资金流（价量重心 × 成交额占比）
  const rawFlow = new Array(n).fill(0);
  for (let i = 0; i < n; i++) {
    const rng = Math.max(H[i] - L[i], C[i] * 0.005);
    const dir = ((C[i] - O[i]) * 0.65 + ((C[i] - L[i]) - (H[i] - C[i])) * 0.35) / rng;
    rawFlow[i] = Math.round(dir * volWan[i] * 100) / 100;
  }
  const flowMa5 = _rollingMeanJs(rawFlow, 5);

  const ohlcSlice = [], volBars = [], lifeSlice = [], brkSlice = [], upRail = [], dnRail = [];
  const c1Marks = [], c2Bars = [], c2Marks = [], c4Pos = [], c4Neg = [], squeezeArr = [], c4Er = [];
  const lRows = [[], [], [], [], [], []]; // 6灯矩阵：[大势, 多空, 量能, 承接, 动能, 拐点]
  const s2Marks = [];

  for (let k = st; k < n; k++) {
    const xi = k - st;
    const ok = O[k], ck = C[k], hk = H[k], lk = L[k], vk = volWan[k];
    const prevC = k > 0 ? C[k - 1] : ok;
    const pctk = prevC > 0 ? ((ck - prevC) / prevC * 100.0) : 0;
    ohlcSlice.push([ok, ck, lk, hk]);
    volBars.push({ value: vk, itemStyle: { color: ck >= ok ? "#ef4444" : "#22c55e" } });

    const bVal = bbi[k] || ma20[k] || ck;
    lifeSlice.push(ck >= bVal ? bVal : null);
    brkSlice.push(ck < bVal ? bVal : null);

    // 20日布林上下轨 & 缩量压紧
    let std20 = 0;
    if (k >= 19 && ma20[k]) {
      let s2 = 0;
      for (let j = k - 19; j <= k; j++) { const df = C[j] - ma20[k]; s2 += df * df; }
      std20 = Math.sqrt(s2 / 20.0);
    }
    const ub = ma20[k] ? Math.round((ma20[k] + 2 * std20) * 100) / 100 : null;
    const lb = ma20[k] ? Math.round((ma20[k] - 2 * std20) * 100) / 100 : null;
    upRail.push(ub); dnRail.push(lb);
    const bw = (ma20[k] && ub && lb) ? ((ub - lb) / Math.max(ma20[k], 0.01)) : 0.2;
    const isSq = bw < 0.13 && mv5[k] && mv20[k] && mv5[k] <= mv20[k] * 1.05;
    squeezeArr.push(Boolean(isSq));

    // 趋势效率 ER（10日）
    let erVal = 1.5;
    if (k >= 10) {
      let path = 0;
      for (let j = k - 9; j <= k; j++) path += Math.abs(C[j] - C[j - 1]);
      erVal = path > 1e-6 ? Math.round((Math.abs(C[k] - C[k - 10]) / path * 5.0) * 100) / 100 : 1.0;
    }
    c4Er.push(erVal);

    // 6灯矩阵（1大势 / 2多空 / 3量能 / 4承接 / 5动能 / 6拐点）
    const d1 = Boolean(ma20[k] && ck >= ma20[k] && (k === 0 || !ma20[k - 1] || ma20[k] >= ma20[k - 1] * 0.998));
    const d2 = Boolean(ck >= bVal);
    const d3 = Boolean(mv5[k] && ((ck >= ok && vk >= mv5[k] * 0.95) || udvSeries[k] >= 1.18));
    const closePos = (hk > lk) ? ((ck - lk) / (hk - lk)) : 0.5;
    const d4 = Boolean(closePos >= 0.55 || pctk >= 0.5);
    const d5 = Boolean(ma5[k] && ma10[k] && ma5[k] >= ma10[k] && ck >= ma5[k]);
    const d6 = Boolean(dif[k] >= dea[k] && (k === 0 || dif[k] >= dif[k - 1]));
    const lFlags = [d1, d2, d3, d4, d5, d6];
    const litCnt = lFlags.filter(Boolean).length;
    for (let li = 0; li < 6; li++) lRows[li].push(lFlags[li] ? "#ef4444" : "#1f2937");

    // 汉字标志检测（四核：启/底/突/攻/推/吸/落/破）
    let hi20Prev = 0, lo20Prev = Infinity;
    for (let j = Math.max(0, k - 20); j < k; j++) { if (H[j] > hi20Prev) hi20Prev = H[j]; if (L[j] < lo20Prev) lo20Prev = L[j]; }
    const volRatio5 = (mv5[k] && mv5[k] > 0) ? (vk / mv5[k]) : 1.0;
    const isTu = hi20Prev > 0 && ck > hi20Prev && volRatio5 >= 1.35 && pctk >= 2.5;
    const isQi = k > 0 && C[k - 1] <= (bbi[k - 1] || prevC) * 1.005 && ck > bVal * 1.008 && pctk >= 2.0 && volRatio5 >= 1.25 && litCnt >= 4;
    const isDi = lo20Prev < Infinity && lk <= lo20Prev * 1.03 && closePos >= 0.62 && pctk >= 1.2 && ck < (ma60[k] || ck * 1.2);
    const isXi = d2 && d5 && pctk >= -2.5 && pctk <= 0.8 && volRatio5 <= 0.88 && lk <= (ma5[k] || ck) * 1.015;
    const isGong = pctk >= 5.0 && volRatio5 >= 1.5 && litCnt >= 5;
    const isTui = d1 && d2 && d5 && pctk >= 1.5 && pctk < 5.0 && volRatio5 >= 1.1;
    const isPo = k > 0 && C[k - 1] >= (bbi[k - 1] || prevC) && ck < bVal * 0.992 && pctk <= -2.0;
    const isLuo = (hk - Math.max(ok, ck)) > Math.max(Math.abs(ck - ok), ck * 0.012) * 1.6 && volRatio5 >= 1.5 && pctk < 1.5;

    let posLbl = "", posVal = 0, negLbl = "", negVal = 0;
    if (isTu) { posLbl = "突"; posVal = 5; c1Marks.push([xi, lk, "突", "#facc15", "low"]); }
    else if (isQi) { posLbl = "启"; posVal = 5; c1Marks.push([xi, lk, "启", "#facc15", "low"]); }
    else if (isGong) { posLbl = "攻"; posVal = 4; c1Marks.push([xi, lk, "攻", "#fb7185", "low"]); }
    else if (isDi) { posLbl = "底"; posVal = 3; c1Marks.push([xi, lk, "底", "#38bdf8", "low"]); }
    else if (isXi) { posLbl = "吸"; posVal = 3; c1Marks.push([xi, lk, "吸", "#4ade80", "low"]); }
    else if (isTui && xi % 3 === 0) { posLbl = "推"; posVal = 2; }

    if (isPo) { negLbl = "破"; negVal = -4; c1Marks.push([xi, hk, "破", "#00e676", "high"]); }
    else if (isLuo) { negLbl = "落"; negVal = -3; c1Marks.push([xi, hk, "落", "#fb923c", "high"]); }

    c4Pos.push({ value: posVal, lbl: posLbl, itemStyle: { color: posVal >= 5 ? "#ef4444" : (posVal >= 3 ? "#f59e0b" : "#38bdf8") } });
    c4Neg.push({ value: negVal, lbl: negLbl, itemStyle: { color: "#22c55e" } });

    const fv = rawFlow[k];
    c2Bars.push({ value: fv, itemStyle: { color: fv >= 0 ? "#ef4444" : "#22c55e" } });
    if (isTu || isQi) c2Marks.push([xi, fv, isTu ? "突" : "启", "#facc15"]);
    else if (isPo) c2Marks.push([xi, fv, "破", "#22c55e"]);

    // 系统二专属标记（首板 / 底部起爆）
    const isZtBar = pctk >= 9.4 && Math.abs(ck - hk) <= Math.max(0.02, ck * 0.002);
    if (isZtBar) s2Marks.push([xi, lk, "首", "#facc15"]);
    else if (pctk >= 4.2 && volRatio5 >= 1.5 && winSeries[k] >= 50 && ovSeries[k] <= 18) s2Marks.push([xi, lk, "起", "#38bdf8"]);
  }

  const lastLitCnt = lRows.reduce((s, row) => s + (row[row.length - 1] === "#ef4444" ? 1 : 0), 0);
  const lastPosLbl = (c4Pos[c4Pos.length - 1] && c4Pos[c4Pos.length - 1].lbl) || "";
  const lastNegLbl = (c4Neg[c4Neg.length - 1] && c4Neg[c4Neg.length - 1].lbl) || "";

  // 4) 本地自选健康体检分（严格<=45底座，绝不冒充四核主战高分）
  let localHealth = Math.min(lastLitCnt * 2, 12);
  const lastBbi = bbi[n - 1] || ma20Now;
  if (curPx >= lastBbi * 0.998) localHealth += 7;
  if (curPx >= ma60Now) localHealth += 5;
  if (scrVal <= 11.5) localHealth += 9; else if (scrVal <= 15.0) localHealth += 6; else if (scrVal <= 20.0) localHealth += 3;
  if (sup010Pct >= 35.0) localHealth += 7; else if (sup010Pct >= 18.0) localHealth += 4;
  if (udv10 >= 1.2) localHealth += 5;
  localHealth = Math.max(8, Math.min(45, Math.round(localHealth)));

  return {
    local_health: localHealth,
    deep_audit: {
      chip_shape: chipShape, scr: scrVal, winner: winPct, main_peak_px: mainPeakPx,
      chip70_lo: c15, chip70_hi: c85, dev_peak_pct: devPeakPct,
      ov_2_12_pct: ov212Pct, ov_all_pct: ovAllPct, sup_0_10_pct: sup010Pct,
      first_res_px: firstResPx, first_res_src: firstResSrc, up_space_pct: upSpacePct,
      first_sup_px: firstSupPx, first_sup_src: firstSupSrc, dn_risk_pct: dnRiskPct,
      rr_space: rrSpace, udv10: udv10, ease_score: easeSc,
      pull_grade: pullGrade, pull_tone: pullTone, chase_ban_px: chaseBanPx,
      chip_text: chipText, pressure_text: pressureText, ease_text: easeText, zone_text: zoneText,
    },
    chip_profile: {
      cur_px: Math.round(curPx * 100) / 100, main_peak_px: mainPeakPx,
      first_res_px: firstResPx, first_sup_px: firstSupPx,
      chip70_lo: c15, chip70_hi: c85, ov_2_12_pct: ov212Pct, sup_0_10_pct: sup010Pct,
      bars: chipBars,
    },
    sys2_chart: {
      cond_cn: (r && r.sys2_card && r.sys2_card.tier_cn) || "自选本地秒算",
      dates: dSlice, ohlc: ohlcSlice,
      ma5: ma5.slice(st), ma10: ma10.slice(st), ma20: ma20.slice(st), ma60: ma60.slice(st),
      marks: s2Marks,
      buy_line: bHi, stop_line: stopLineV,
      win_chip: winSeries.slice(st), ov_ratio: ovSeries.slice(st), udv10: udvSeries.slice(st),
      vol_bars: volBars, mv5: mv5.slice(st), mv20: mv20.slice(st),
      last_win_chip: winPct, last_ov_ratio: ov212Pct, last_udv10: udv10,
    },
    local_lights: lastLitCnt,
    local_c1_cmd: `本地秒算 · ${lastPosLbl ? "命中[" + lastPosLbl + "]" : (lastNegLbl ? "警惕[" + lastNegLbl + "]" : "生命线" + Number(lastBbi || curPx).toFixed(2))} · ${lastLitCnt}灯亮`,
    local_c2_top: `估算资金 ${rawFlow[n - 1] >= 0 ? "+" : ""}${rawFlow[n - 1].toFixed(1)}万手`,
    local_c3_top: `实时六灯 ${lastLitCnt}/6 亮`,
    local_k: {
      dates: dSlice, ohlc: ohlcSlice,
      ma5: ma5.slice(st), life: lifeSlice, brk_line: brkSlice, ma60: ma60.slice(st),
      up_rail: upRail, dn_rail: dnRail,
      c1_marks: c1Marks,
      c2_bars: c2Bars, c2_ma: flowMa5.slice(st), c2_marks: c2Marks,
      l_rows: lRows,
      c4_pos: c4Pos, c4_neg: c4Neg, squeeze: squeezeArr, c4_er: c4Er,
      is_local_only: true,
    },
  };
}

// 手机本地 0.5~1 秒给单只股票直出筹码峰+深度体检+全套图（绝不覆盖后端已算好的四核汉字标志与六灯！）
async function hydrateStockLocalFast(code, forceHist = false, qtOverride = null) {
  const c = String(code || "").trim();
  const r = (STATE.rows || []).find(x => String(x.code || "").trim() === c);
  if (!r) return null;
  const { bars, qt } = await fetchDailyKlineCached(c, forceHist, qtOverride);
  if (qt && qt.price > 0) {
    r.price = qt.price; r.change_pct = qt.change_pct;
    if (qt.mv > 0) r.mv = qt.mv;
    if (qt.hsl != null) r.hsl = qt.hsl;
    if (qt.amt_wan > 0) { r.raw_amt_wan = qt.amt_wan; r.amt_wan = qt.amt_wan; }
  }
  if (!bars || bars.length < 25) return null;
  const bundle = computeLocalFastBundleJs(bars, r);
  if (!bundle) return null;

  r.deep_audit = bundle.deep_audit;
  r.scr = bundle.deep_audit.scr;
  r.winner = bundle.deep_audit.winner;
  r.lights = bundle.local_lights;
  r.diag_6d = calcSixDimDiagJs(bars, r, bundle.deep_audit, r.lw_3layer);

  const existing = CHARTS_MAP[c];
  if (existing && !existing.is_local_only && Array.isArray(existing.l_rows) && existing.l_rows.length === 6) {
    // 已有后端真实四核4联图：100% 保护后端真实六灯和汉字标志，只刷新当日最后一根K线与筹码峰图！
    existing.chip_profile = bundle.chip_profile;
    existing.sys2_chart = Object.assign({}, existing.sys2_chart || {}, bundle.sys2_chart, {
      marks: (existing.sys2_chart && existing.sys2_chart.marks) || [],
      cond_cn: (existing.sys2_chart && existing.sys2_chart.cond_cn) || bundle.sys2_chart.cond_cn,
    });
    if (Array.isArray(existing.ohlc) && existing.ohlc.length && bundle.local_k.ohlc.length) {
      const lastBar = bundle.local_k.ohlc[bundle.local_k.ohlc.length - 1];
      const lastDateMmdd = bundle.local_k.dates[bundle.local_k.dates.length - 1];
      if (existing.dates[existing.dates.length - 1] === lastDateMmdd) {
        existing.ohlc[existing.ohlc.length - 1] = lastBar;
      }
    }
  } else {
    // 新加自选尚无后端图：用本地秒算结果立即出齐「四核专属4联图 + 首板专属4联图 + 300日筹码峰」，0.5秒双视角完全独立！
    CHARTS_MAP[c] = Object.assign({}, bundle.local_k, {
      chip_profile: bundle.chip_profile,
      sys2_chart: bundle.sys2_chart,
      is_local_only: true,
    });
    r.lights = bundle.local_lights;
    r.c1_cmd = bundle.local_c1_cmd;
    r.c2_top = bundle.local_c2_top;
    r.c2_bot = "红柱净流入 ｜ 绿柱净流出 ｜ 虚线五日资金均线";
    r.c3_top = bundle.local_c3_top;
    r.c3_bot = "一大势 · 二多空 · 三量能 · 四承接 · 五动能 · 六拐点（红亮达标）";
    r.c4_top = "积极信号(启/底/突/攻/推/吸) vs 风控排雷(破/落) · 黄点=缩量压紧 · 紫线=趋势效率";
    r.c4_bot = "手机本地实时精算完成";
    if (r.need_calc) {
      r.health_score = bundle.local_health;
      r.focus_score = bundle.local_health;
      const lw = r.lw_3layer || {};
      const newSc = lw.has_lw ? calcSys1RankScoreJs(r, Number(lw.mp_wan || 0), Number(lw.ap_wan || 0), Number(r.raw_amt_wan || 0)) : bundle.local_health;
      r.rank_score = newSc;
      if (r.sys1_card) {
        r.sys1_card.rank_score = newSc;
        r.sys1_card.tier_cn = "自选秒检(四核)";
        r.sys1_card.headline = `🔎 四核秒检完成 · ${bundle.deep_audit.pull_grade.split("·")[0]} · ${bundle.local_lights}灯亮`;
        r.sys1_card.plain_diag.status_line = `手机本地 0.5 秒完成四核全套体检（含汉字标志与六灯排座）：${bundle.deep_audit.chip_shape}，获利盘 ${Math.round(bundle.deep_audit.winner)}%，近压套牢 ${bundle.deep_audit.ov_2_12_pct}%，盈亏比 ${bundle.deep_audit.rr_space}:1。`;
        r.sys1_card.plain_diag.action_line = `${bundle.deep_audit.zone_text}（动手前点上方「⚡ 一键更新」查老王明暗盘即可自动算入主力加减分）`;
      }
      if (r.sys2_card) {
        r.sys2_card.tier_cn = "自选秒检(首板起爆)";
        r.sys2_card.headline = `🔎 首板起爆秒检 · 获利${Math.round(bundle.deep_audit.winner)}% · 压顶${bundle.deep_audit.ov_2_12_pct}% · 量比${bundle.deep_audit.udv10}倍`;
        r.sys2_card.plain_diag.status_line = `手机本地 0.5 秒完成首板起爆专属体检：当前获利盘 ${Math.round(bundle.deep_audit.winner)}%，上方2~12%套牢压顶 ${bundle.deep_audit.ov_2_12_pct}%（<15%为低套牢门槛），近10日吸筹量比 ${bundle.deep_audit.udv10}倍。`;
        r.sys2_card.plain_diag.action_line = `${bundle.deep_audit.ov_2_12_pct <= 15 && bundle.deep_audit.udv10 >= 1.2 ? "筹码压顶轻且近10日吸筹量比达标，具备底部蓄势起爆潜质，留意10日均线支撑与尾盘稳均价。" : "当前筹码或量比暂未达到首板/起爆主升门槛，建议继续观察量能与10日均线位置。"}`;
      }
      r.hit_summary = `本地秒检 · ${bundle.local_lights}灯亮 · 压顶${bundle.deep_audit.ov_2_12_pct}%`;
      r.need_calc = false;
      r.local_calc_done = true;
    }
  }
  return bundle;
}

async function fastRefreshCurrentStock() {
  if (!OPEN_CODE) return;
  const c = OPEN_CODE;
  showToast(`⚡ 正在原地秒刷 ${esc(c)} 今日行情、分时、10日曲线与筹码峰…`, "busy");
  const t0 = Date.now();
  try {
    const bundle = await hydrateStockLocalFast(c, false);
    INTRADAY_CACHE[c] = null;
    MULTIDAY_CACHE[`${c}_10`] = null;
    const sec = ((Date.now() - t0) / 1000).toFixed(1);
    if (OPEN_CODE === c) {
      await openStockDetail(c, OPEN_VIEW_SYS, { preserveScroll: true, forceTopFetch: true });
    }
    if (bundle) {
      showToast(`✅ 原地秒刷成功（${sec}秒 · 仅更新今日数据，位置未跳动）`, "done", 3200);
    } else {
      showToast(`⚠️ 今日行情刷新偏慢（${sec}秒），已保留原有视图，可点重试`, "warn", 4200, () => fastRefreshCurrentStock());
    }
  } catch (e) {
    showToast(`❌ 秒刷失败：${esc((e && e.message) || e)}`, "err", 5000, () => fastRefreshCurrentStock());
  }
}

async function ensureChartsLoaded(force = false) {
  if (CHARTS_LOADED && !force) return CHARTS_MAP;
  try {
    const resp = await fetch("./charts.json?_=" + Date.now(), { cache: "no-store" });
    if (resp.ok) {
      const obj = await resp.json();
      if (obj && typeof obj === "object") { CHARTS_MAP = obj; CHARTS_LOADED = true; }
    }
  } catch (_) {}
  return CHARTS_MAP;
}

function buildIntradaySlots() {
  const slots = [], p = n => String(n).padStart(2, "0");
  for (let m = 9 * 60 + 30; m <= 11 * 60 + 30; m++) slots.push(`${p(Math.floor(m / 60))}:${p(m % 60)}`);
  for (let m = 13 * 60 + 1; m <= 15 * 60; m++) slots.push(`${p(Math.floor(m / 60))}:${p(m % 60)}`);
  return slots;
}
const FS_SLOTS = buildIntradaySlots();

async function fetchIntradayData(code, force = false) {
  const c = String(code).trim();
  const cached = INTRADAY_CACHE[c];
  if (!force && cached && (Date.now() - cached.ts) < 12000) return cached.data;
  const sym = getPrefix(c) + c;
  const data = await new Promise(resolve => {
    const vName = `_dwlFs_${sym}_${Math.floor(Math.random() * 100000)}`;
    const sc = document.createElement("script");
    let done = false;
    const fin = (val) => {
      if (done) return; done = true; clearTimeout(tm);
      try { delete window[vName]; } catch (_) {}
      try { sc.remove(); } catch (_) {}
      resolve(val);
    };
    const tm = setTimeout(() => fin(null), 4500);
    sc.onload = () => {
      try {
        const node = window[vName] && window[vName].data && window[vName].data[sym];
        const arr = node && node.data && Array.isArray(node.data.data) ? node.data.data : [];
        const qt = node && node.qt && Array.isArray(node.qt[sym]) ? node.qt[sym] : [];
        const preC = parseFloat(qt[4] || 0);
        if (arr.length && preC > 0) {
          const byT = {};
          arr.forEach(line => {
            const p = String(line || "").trim().split(/\s+/);
            if (p.length >= 4) {
              const hm = `${p[0].slice(0, 2)}:${p[0].slice(2, 4)}`;
              const px = parseFloat(p[1]), cv = parseFloat(p[2]), ca = parseFloat(p[3]);
              const avg = (cv > 0 && ca > 0) ? (ca / (cv * 100)) : px;
              if (!isNaN(px) && px > 0) byT[hm] = { px, avg: (avg > preC * 0.8 && avg < preC * 1.2) ? Math.round(avg * 100) / 100 : px };
            }
          });
          const prices = [], avgs = [];
          let lastPx = null, lastAvg = null, lastHm = "";
          FS_SLOTS.forEach(hm => {
            if (byT[hm]) { prices.push(byT[hm].px); avgs.push(byT[hm].avg); lastPx = byT[hm].px; lastAvg = byT[hm].avg; lastHm = hm; }
            else { prices.push(null); avgs.push(null); }
          });
          if (lastPx !== null) return fin({ code: c, preClose: preC, times: FS_SLOTS, prices, avgs, lastPx, lastAvg, lastHm });
        }
      } catch (_) {}
      fin(null);
    };
    sc.onerror = () => fin(null);
    sc.src = `https://web.ifzq.gtimg.cn/appstock/app/minute/query?_var=${vName}&code=${sym}&_=${Date.now()}`;
    document.head.appendChild(sc);
  });
  if (data) INTRADAY_CACHE[c] = { ts: Date.now(), data };
  return data;
}

function jsonpReq(url, cbParam = "cb", timeoutMs = 4800) {
  return new Promise(resolve => {
    const cb = `_dwlJp_${Date.now()}_${Math.floor(Math.random() * 1000000)}`;
    const sc = document.createElement("script");
    let done = false;
    const fin = v => {
      if (done) return; done = true; clearTimeout(tm);
      try { delete window[cb]; } catch (_) { window[cb] = undefined; }
      try { sc.remove(); } catch (_) {}
      resolve(v);
    };
    const tm = setTimeout(() => fin(null), timeoutMs);
    window[cb] = res => fin(res);
    sc.onerror = () => fin(null);
    const sep = url.includes("?") ? "&" : "?";
    sc.src = `${url}${sep}${cbParam}=${cb}&_=${Date.now()}`;
    document.head.appendChild(sc);
  });
}

// 5日连续分时折线抓取（优先东财5日逐分 -> 备用腾讯5日分时，100%免费零CORS）
async function fetchMultiDay5Data(code, force = false) {
  const c = String(code).trim();
  const ck = `${c}_5`;
  const hit = MULTIDAY_CACHE[ck];
  if (!force && hit && (Date.now() - hit.ts) < 25000) return hit.data;

  const secid = `${getPrefix(c) === "sh" ? "1" : "0"}.${c}`;
  // 1) 东财 trends2 ndays=5（含精确分时均价）
  const em = await jsonpReq(
    `https://push2.eastmoney.com/api/qt/stock/trends2/get?fields1=f1,f2,f3,f4,f5,f6,f7,f8,f9,f10,f11,f12,f13&fields2=f51,f52,f53,f54,f55,f56,f57,f58&secid=${secid}&ndays=5&iscr=0`,
    "cb", 4800
  );
  if (em && em.data && Array.isArray(em.data.trends) && em.data.trends.length >= 20) {
    const preC = Number(em.data.preClose || 0);
    const times = [], prices = [], avgs = [], vols = [], dates = [], dayStarts = [];
    let lastDay = "", prevPx = preC;
    em.data.trends.forEach((line, idx) => {
      const p = String(line || "").split(",");
      if (p.length < 8) return;
      const dt = p[0].trim();
      const dayStr = dt.slice(5, 10);
      const px = parseFloat(p[2]), avg = parseFloat(p[7]), vol = parseFloat(p[5]);
      if (isNaN(px) || px <= 0) return;
      if (dayStr !== lastDay) {
        dayStarts.push({ idx: times.length, day: dayStr });
        lastDay = dayStr;
      }
      times.push(dt.slice(5, 16));
      dates.push(dayStr);
      prices.push(px);
      avgs.push((!isNaN(avg) && avg > 0) ? avg : px);
      vols.push({ value: isNaN(vol) ? 0 : vol, itemStyle: { color: px >= prevPx ? "#ef4444" : "#22c55e" } });
      prevPx = px;
    });
    if (prices.length >= 20) {
      const out = { code: c, days: dayStarts.length, modeLabel: `${dayStarts.length}日连续分时`, preClose: preC || prices[0], times, dates, prices, avgs, vols, dayStarts };
      MULTIDAY_CACHE[ck] = { ts: Date.now(), data: out };
      return out;
    }
  }

  // 2) 备用：腾讯5日分时（day/query）
  const sym = getPrefix(c) + c;
  const qq5 = await new Promise(resolve => {
    const vName = `_dwlD5_${sym}_${Math.floor(Math.random() * 100000)}`;
    const sc = document.createElement("script");
    let done = false;
    const fin = v => { if (done) return; done = true; clearTimeout(tm); try { delete window[vName]; } catch (_) {} try { sc.remove(); } catch (_) {} resolve(v); };
    const tm = setTimeout(() => fin(null), 4800);
    sc.onload = () => {
      try {
        const node = window[vName] && window[vName].data && window[vName].data[sym];
        const arr = node && Array.isArray(node.data) ? node.data.slice() : [];
        if (arr.length) {
          arr.sort((a, b) => String(a.date || "").localeCompare(String(b.date || "")));
          const times = [], prices = [], avgs = [], vols = [], dates = [], dayStarts = [];
          const basePre = parseFloat(arr[0].prec || 0) || 0;
          let prevPx = basePre;
          arr.forEach(dObj => {
            const ds = String(dObj.date || "");
            const dayStr = ds.length === 8 ? `${ds.slice(4, 6)}-${ds.slice(6, 8)}` : ds;
            const dPre = parseFloat(dObj.prec || 0) || prevPx;
            const lines = Array.isArray(dObj.data) ? dObj.data : [];
            if (!lines.length) return;
            dayStarts.push({ idx: times.length, day: dayStr });
            let prevCumV = 0;
            lines.forEach(ln => {
              const p = String(ln || "").trim().split(/\s+/);
              if (p.length < 4) return;
              const hm = `${p[0].slice(0, 2)}:${p[0].slice(2, 4)}`;
              const px = parseFloat(p[1]), cv = parseFloat(p[2]), ca = parseFloat(p[3]);
              if (isNaN(px) || px <= 0) return;
              const mv = Math.max(0, cv - prevCumV);
              prevCumV = cv;
              let avg = (cv > 0 && ca > 0) ? (ca / (cv * 100)) : px;
              if (dPre > 0 && (avg < dPre * 0.8 || avg > dPre * 1.2)) avg = px;
              times.push(`${dayStr} ${hm}`);
              dates.push(dayStr);
              prices.push(px);
              avgs.push(Math.round(avg * 100) / 100);
              vols.push({ value: mv, itemStyle: { color: px >= (prevPx || px) ? "#ef4444" : "#22c55e" } });
              prevPx = px;
            });
          });
          if (prices.length >= 20) {
            return fin({ code: c, days: dayStarts.length, modeLabel: `${dayStarts.length}日连续分时`, preClose: basePre || prices[0], times, dates, prices, avgs, vols, dayStarts });
          }
        }
      } catch (_) {}
      fin(null);
    };
    sc.onerror = () => fin(null);
    sc.src = `https://web.ifzq.gtimg.cn/appstock/app/day/query?_var=${vName}&code=${sym}&_=${Date.now()}`;
    document.head.appendChild(sc);
  });
  if (qq5) MULTIDAY_CACHE[ck] = { ts: Date.now(), data: qq5 };
  return qq5;
}

// 10日连续多日折线抓取（东财5分钟×480根=真10日 -> 备用腾讯m5×480根 -> 兜底降级5日分时）
async function fetchMultiDay10Data(code, force = false) {
  const c = String(code).trim();
  const ck = `${c}_10`;
  const hit = MULTIDAY_CACHE[ck];
  if (!force && hit && (Date.now() - hit.ts) < 30000) return hit.data;

  const buildFromBars = (rawBars, srcTag) => {
    if (!rawBars || rawBars.length < 30) return null;
    const dayList = [];
    const seenD = new Set();
    rawBars.forEach(b => { if (!seenD.has(b.dayFull)) { seenD.add(b.dayFull); dayList.push(b.dayFull); } });
    const keepDays = new Set(dayList.slice(-10));
    const bars = rawBars.filter(b => keepDays.has(b.dayFull));
    if (bars.length < 20) return null;

    const times = [], prices = [], avgs = [], vols = [], dates = [], dayStarts = [];
    let lastDay = "", cumAmt = 0, cumVol = 0, prevPx = bars[0].o || bars[0].c;
    bars.forEach(b => {
      const dayMmdd = b.dayFull.slice(5, 10);
      if (b.dayFull !== lastDay) {
        dayStarts.push({ idx: times.length, day: dayMmdd });
        lastDay = b.dayFull;
        cumAmt = 0; cumVol = 0;
      }
      const typ = (b.h + b.l + b.c * 2) / 4.0;
      const vUse = Math.max(b.v, 0);
      cumVol += vUse;
      cumAmt += (b.amt > 0 ? b.amt : (typ * vUse * 100.0));
      let vwap = (cumVol > 0 && cumAmt > 0) ? (cumAmt / (cumVol * 100.0)) : b.c;
      if (vwap < b.c * 0.8 || vwap > b.c * 1.2) vwap = b.c;
      times.push(`${dayMmdd} ${b.hm}`);
      dates.push(dayMmdd);
      prices.push(b.c);
      avgs.push(Math.round(vwap * 100) / 100);
      vols.push({ value: vUse, itemStyle: { color: b.c >= prevPx ? "#ef4444" : "#22c55e" } });
      prevPx = b.c;
    });
    return {
      code: c, days: dayStarts.length,
      modeLabel: `${dayStarts.length}日连续多日折线(${srcTag})`,
      preClose: bars[0].o || bars[0].c,
      times, dates, prices, avgs, vols, dayStarts,
    };
  };

  // 1) 优先东财 5 分钟 K 线（480根 = 精确 10 个交易日，含真实成交额）
  const secid = `${getPrefix(c) === "sh" ? "1" : "0"}.${c}`;
  const em5m = await jsonpReq(
    `https://push2his.eastmoney.com/api/qt/stock/kline/get?secid=${secid}&klt=5&fqt=1&lmt=485&end=20500101&fields1=f1,f2,f3,f4,f5,f6&fields2=f51,f52,f53,f54,f55,f56,f57`,
    "cb", 4800
  );
  if (em5m && em5m.data && Array.isArray(em5m.data.klines) && em5m.data.klines.length >= 40) {
    const rawBars = em5m.data.klines.map(line => {
      const p = String(line || "").split(",");
      if (p.length < 7) return null;
      const dt = p[0].trim();
      return { dayFull: dt.slice(0, 10), hm: dt.slice(11, 16), o: parseFloat(p[1]), c: parseFloat(p[2]), h: parseFloat(p[3]), l: parseFloat(p[4]), v: parseFloat(p[5]), amt: parseFloat(p[6]) };
    }).filter(x => x && x.c > 0);
    const out = buildFromBars(rawBars, "5分精度");
    if (out) { MULTIDAY_CACHE[ck] = { ts: Date.now(), data: out }; return out; }
  }

  // 2) 备用：腾讯 5 分钟 mkline（480根 = 精确 10 个交易日）
  const sym = getPrefix(c) + c;
  const qq10 = await new Promise(resolve => {
    const vName = `_dwlM5_${sym}_${Math.floor(Math.random() * 100000)}`;
    const sc = document.createElement("script");
    let done = false;
    const fin = v => { if (done) return; done = true; clearTimeout(tm); try { delete window[vName]; } catch (_) {} try { sc.remove(); } catch (_) {} resolve(v); };
    const tm = setTimeout(() => fin(null), 4800);
    sc.onload = () => {
      try {
        const node = window[vName] && window[vName].data && window[vName].data[sym];
        const arr = node && Array.isArray(node.m5) ? node.m5 : [];
        if (arr.length >= 40) {
          const rawBars = arr.map(row => {
            if (!Array.isArray(row) || row.length < 6) return null;
            const t = String(row[0] || "");
            if (t.length < 12) return null;
            return {
              dayFull: `${t.slice(0, 4)}-${t.slice(4, 6)}-${t.slice(6, 8)}`,
              hm: `${t.slice(8, 10)}:${t.slice(10, 12)}`,
              o: parseFloat(row[1]), c: parseFloat(row[2]), h: parseFloat(row[3]), l: parseFloat(row[4]), v: parseFloat(row[5]), amt: 0,
            };
          }).filter(x => x && x.c > 0);
          return fin(buildFromBars(rawBars, "5分精度"));
        }
      } catch (_) {}
      fin(null);
    };
    sc.onerror = () => fin(null);
    sc.src = `https://ifzq.gtimg.cn/appstock/app/kline/mkline?_var=${vName}&param=${sym},m5,,485&_=${Date.now()}`;
    document.head.appendChild(sc);
  });
  if (qq10) { MULTIDAY_CACHE[ck] = { ts: Date.now(), data: qq10 }; return qq10; }

  // 3) 兜底降级为 5 日连续分时，保证永不开天窗
  const fb5 = await fetchMultiDay5Data(c, force);
  if (fb5) return Object.assign({}, fb5, { modeLabel: `${fb5.days}日连续分时(10日源暂忙自动切5日)` });
  return null;
}

// 复刻通达信/东财「多日」连续划线图（白线现价 + 黄线日内均价 + 每日竖虚分割线 + 底部成交量柱）
function buildMultiDayOption(md, ruler, isZoomed) {
  const validP = md.prices.filter(v => v != null && v > 0);
  const pMax = validP.length ? Math.max(...validP) : md.preClose * 1.05;
  const pMin = validP.length ? Math.min(...validP) : md.preClose * 0.95;
  const pad = Math.max((pMax - pMin) * 0.10, md.preClose * 0.006);
  const yMin = Math.round((pMin - pad) * 100) / 100;
  const yMax = Math.round((pMax + pad) * 100) / 100;
  const dayStartIdxMap = {};
  const xLines = [];
  (md.dayStarts || []).forEach((ds, k) => {
    dayStartIdxMap[ds.idx] = ds.day;
    if (k > 0) xLines.push({ xAxis: ds.idx, lineStyle: { color: "rgba(148,163,184,0.28)", type: "dashed", width: 1 } });
  });
  const yLines = [{ yAxis: md.preClose, lineStyle: { color: "rgba(148,163,184,0.4)", type: "dashed", width: 1 }, label: { show: isZoomed, formatter: `基准 ${Number(md.preClose).toFixed(2)}`, color: "#94a3b8", fontSize: 10 } }];
  if (ruler && Number(ruler.stop_line) >= yMin && Number(ruler.stop_line) <= yMax) {
    yLines.push({ yAxis: ruler.stop_line, lineStyle: { color: "rgba(239,68,68,0.65)", type: "dotted", width: 1.1 }, label: { show: isZoomed, formatter: `止损 ${Number(ruler.stop_line).toFixed(2)}`, color: "#f87171", fontSize: 10 } });
  }
  if (ruler && Number(ruler.buy_hi) >= yMin && Number(ruler.buy_hi) <= yMax) {
    yLines.push({ yAxis: ruler.buy_hi, lineStyle: { color: "rgba(34,197,94,0.65)", type: "dotted", width: 1.1 }, label: { show: isZoomed, formatter: `买区 ${Number(ruler.buy_hi).toFixed(2)}`, color: "#4ade80", fontSize: 10 } });
  }
  const fs = isZoomed ? 11 : 9.5;
  return {
    backgroundColor: "#0b0e14", animation: false,
    axisPointer: isZoomed ? { link: [{ xAxisIndex: "all" }] } : undefined,
    tooltip: isZoomed ? { trigger: "axis", confine: true } : { show: false },
    grid: [
      { left: isZoomed ? 48 : 40, right: 10, top: 12, height: "64%" },
      { left: isZoomed ? 48 : 40, right: 10, top: "80%", height: "14%" },
    ],
    xAxis: [
      {
        type: "category", gridIndex: 0, data: md.times, boundaryGap: false,
        axisLine: { lineStyle: { color: "#1e293b" } }, axisTick: { show: false },
        axisLabel: {
          color: "#94a3b8", fontSize: fs, interval: 0,
          formatter: (val, idx) => dayStartIdxMap[idx] || "",
        },
      },
      { type: "category", gridIndex: 1, data: md.times, boundaryGap: false, axisLabel: { show: false }, axisTick: { show: false }, axisLine: { show: false } },
    ],
    yAxis: [
      { gridIndex: 0, min: yMin, max: yMax, splitLine: { lineStyle: { color: "#1b2230" } }, axisLabel: { color: "#94a3b8", fontSize: fs } },
      { gridIndex: 1, splitNumber: 2, splitLine: { show: false }, axisLabel: { show: false } },
    ],
    series: [
      {
        name: "分时价格", type: "line", xAxisIndex: 0, yAxisIndex: 0, data: md.prices, showSymbol: false, smooth: 0.2,
        lineStyle: { width: isZoomed ? 1.8 : 1.45, color: "#e2e8f0" },
        areaStyle: { color: "rgba(56,189,248,0.06)" },
        markLine: { silent: true, symbol: "none", data: xLines.concat(yLines) },
      },
      {
        name: "日内均价", type: "line", xAxisIndex: 0, yAxisIndex: 0, data: md.avgs, showSymbol: false,
        lineStyle: { width: isZoomed ? 1.5 : 1.15, color: "#f59e0b" },
      },
      {
        name: "成交量", type: "bar", xAxisIndex: 1, yAxisIndex: 1, data: md.vols,
      },
    ],
  };
}

// ==================== 一键长图截图引擎（首页 / 个股详情 / 放大图全支持） ====================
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
      if (idx >= urls.length) { H2C_PROMISE = null; return reject(new Error("截图组件加载失败，请检查网络")); }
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
async function captureDomScreenshot(targetEl, opts = {}) {
  if (!targetEl) return;
  const btn = opts.btnId ? document.getElementById(opts.btnId) : null;
  const oldTxt = btn ? btn.textContent : "";
  if (btn) { btn.disabled = true; btn.textContent = "⏳ 截图中..."; }
  showToast(opts.loadingMsg || "📸 正在合成高清长图...", "busy");
  const scrollEl = opts.scrollEl || null;
  const prevScroll = scrollEl ? scrollEl.scrollTop : window.scrollY;
  try {
    const h2c = await loadHtml2Canvas();
    if (scrollEl) scrollEl.scrollTop = 0;
    else if (opts.resetWindowScroll) window.scrollTo(0, 0);
    targetEl.classList.add("capturing-shot");
    await new Promise(r => setTimeout(r, 80));
    let capW = targetEl.scrollWidth;
    if (opts.expandTable) {
      targetEl.querySelectorAll("table").forEach(tb => { if (tb.scrollWidth + 28 > capW) capW = tb.scrollWidth + 28; });
    }
    const canvas = await h2c(targetEl, {
      backgroundColor: opts.bgColor || "#090d16",
      scale: Math.min(window.devicePixelRatio || 2, 2),
      useCORS: true, allowTaint: true, logging: false,
      scrollX: 0, scrollY: 0,
      width: capW, height: Math.max(targetEl.scrollHeight, targetEl.offsetHeight),
      windowWidth: Math.max(document.documentElement.clientWidth, capW + 24),
      windowHeight: Math.max(document.documentElement.clientHeight, targetEl.scrollHeight + 80),
      onclone: clonedDoc => {
        const cEl = targetEl.id ? clonedDoc.getElementById(targetEl.id) : null;
        if (cEl) {
          cEl.style.maxHeight = "none"; cEl.style.overflow = "visible";
          if (opts.expandTable) {
            cEl.style.width = capW + "px"; cEl.style.maxWidth = "none";
            cEl.querySelectorAll(".table-box").forEach(tb => { tb.style.overflow = "visible"; tb.style.width = "auto"; });
            cEl.querySelectorAll("td:first-child, th:first-child").forEach(cell => { cell.style.position = "static"; cell.style.boxShadow = "none"; });
          }
        }
      },
    });
    const dataUrl = canvas.toDataURL("image/png");
    const fname = opts.fname || `实战驾驶舱_${getBjNow().date}.png`;
    try {
      const a = document.createElement("a");
      a.href = dataUrl; a.download = fname;
      document.body.appendChild(a); a.click(); a.remove();
    } catch (_) {}
    document.getElementById("shotPreviewImg").src = dataUrl;
    const dl = document.getElementById("shotDownloadLink");
    dl.href = dataUrl; dl.download = fname;
    document.getElementById("shotModal").classList.add("show");
    showToast("✅ 高清长图已生成！可直接长按预览图保存到相册。", "done", 4500);
  } catch (e) {
    showToast(`❌ 截图失败：${esc((e && e.message) || e)}`, "err", 4500);
  } finally {
    targetEl.classList.remove("capturing-shot");
    if (scrollEl) scrollEl.scrollTop = prevScroll;
    else if (opts.resetWindowScroll) window.scrollTo(0, prevScroll);
    if (btn) { btn.disabled = false; btn.textContent = oldTxt; }
  }
}
function captureHomeScreenshot() {
  const rmName = ACTIVE_ROOM === "hold" ? "实战总台" : (ACTIVE_ROOM === "sys1" ? "四核波段" : "首板起爆");
  captureDomScreenshot(document.getElementById("mainHomeWrap"), {
    btnId: "btnHomeShot", bgColor: getComputedStyle(document.documentElement).getPropertyValue("--bg-canvas").trim() || "#07090f", expandTable: true, resetWindowScroll: true,
    loadingMsg: `📸 正在生成「${rmName}」整页高清长图...`,
    fname: `双系统驾驶舱_${rmName}_${getBjNow().date}.png`,
  });
}
function captureDetailScreenshot() {
  const r = (STATE.rows || []).find(x => String(x.code).trim() === OPEN_CODE);
  const nm = r ? `${r.name}_${OPEN_CODE}` : (OPEN_CODE || "个股");
  const modeNm = OPEN_VIEW_SYS === "sys2" ? "首板起爆" : "四核波段";
  captureDomScreenshot(document.getElementById("detailSheet"), {
    btnId: "btnDetailShot", bgColor: "#090d16", scrollEl: document.getElementById("detailModal"),
    loadingMsg: `📸 正在合成 ${nm}（${modeNm}）高清诊断长图...`,
    fname: `${nm}_${modeNm}_${getBjNow().date}.png`,
  });
}
function captureZoomScreenshot() {
  const r = (STATE.rows || []).find(x => String(x.code).trim() === OPEN_CODE);
  const nm = r ? `${r.name}_${OPEN_CODE}` : (OPEN_CODE || "图表");
  captureDomScreenshot(document.getElementById("zoomSheet"), {
    btnId: "btnZoomShot", bgColor: "#0b101b",
    loadingMsg: `📸 正在截取 ${nm} 高清大图...`,
    fname: `${nm}_大图_${getBjNow().date}.png`,
  });
}

function buildIntradayOption(fsData, ruler, isZoomed) {
  const preC = Number(fsData.preClose || 0);
  const validP = fsData.prices.filter(v => v != null && v > 0);
  const pMax = validP.length ? Math.max(...validP) : preC * 1.02;
  const pMin = validP.length ? Math.min(...validP) : preC * 0.98;
  const maxDiff = Math.max(Math.abs(pMax - preC), Math.abs(pMin - preC), preC * 0.012);
  let lineCol = "#ff453a";
  if (pMax <= preC) lineCol = "#00e676";
  else if (pMin < preC && typeof echarts !== "undefined" && echarts.graphic && echarts.graphic.LinearGradient) {
    const cut = Math.max(0.01, Math.min(0.99, (pMax - preC) / Math.max(pMax - pMin, 0.0001)));
    lineCol = new echarts.graphic.LinearGradient(0, 0, 0, 1, [
      { offset: 0, color: "#ff453a" }, { offset: Math.max(0, cut - 0.002), color: "#ff453a" },
      { offset: Math.min(1, cut + 0.002), color: "#00e676" }, { offset: 1, color: "#00e676" },
    ]);
  }
  const mLines = [{ yAxis: preC, lineStyle: { color: "#64748b", type: "dashed", width: 1.2 }, label: { show: isZoomed, formatter: `昨收 ${preC.toFixed(2)}`, color: "#94a3b8", fontSize: 10 } }];
  if (ruler && Number(ruler.stop_line) > 0 && Math.abs(ruler.stop_line - preC) <= maxDiff * 1.3) {
    mLines.push({ yAxis: ruler.stop_line, lineStyle: { color: "rgba(239,68,68,0.7)", type: "dotted", width: 1.1 }, label: { show: isZoomed, formatter: `止损 ${Number(ruler.stop_line).toFixed(2)}`, color: "#f87171", fontSize: 10 } });
  }
  if (ruler && Number(ruler.buy_hi) > 0 && Math.abs(ruler.buy_hi - preC) <= maxDiff * 1.3) {
    mLines.push({ yAxis: ruler.buy_hi, lineStyle: { color: "rgba(34,197,94,0.7)", type: "dotted", width: 1.1 }, label: { show: isZoomed, formatter: `买区 ${Number(ruler.buy_hi).toFixed(2)}`, color: "#4ade80", fontSize: 10 } });
  }
  return {
    backgroundColor: "#0b0e14", animation: false,
    grid: isZoomed ? { left: 48, right: 16, top: 18, bottom: 26 } : { left: 40, right: 10, top: 12, bottom: 18 },
    tooltip: isZoomed ? { trigger: "axis", confine: true } : { show: false },
    xAxis: { type: "category", data: fsData.times, axisLabel: { color: "#94a3b8", fontSize: isZoomed ? 11 : 9.5, interval: 59 } },
    yAxis: { min: Math.round((preC - maxDiff * 1.15) * 100) / 100, max: Math.round((preC + maxDiff * 1.15) * 100) / 100, splitLine: { lineStyle: { color: "#1b2230" } }, axisLabel: { color: "#94a3b8", fontSize: isZoomed ? 11 : 9.5 } },
    series: [
      { name: "分时现价", type: "line", data: fsData.prices, showSymbol: false, lineStyle: { width: isZoomed ? 2 : 1.6, color: lineCol }, markLine: { silent: true, symbol: "none", data: mLines } },
      { name: "分时均价", type: "line", data: fsData.avgs, showSymbol: false, lineStyle: { width: isZoomed ? 1.5 : 1.1, color: "#facc15" } },
    ],
  };
}

function sliceQuadChart(d, keepN) {
  if (!d || !Array.isArray(d.dates) || d.dates.length <= keepN) return d;
  const off = d.dates.length - keepN;
  const sl = arr => Array.isArray(arr) ? arr.slice(off) : [];
  const shiftMarks = arr => (Array.isArray(arr) ? arr.filter(m => m[0] >= off).map(m => [m[0] - off, ...m.slice(1)]) : []);
  return {
    dates: sl(d.dates), ohlc: sl(d.ohlc), ma5: sl(d.ma5), life: sl(d.life), brk_line: sl(d.brk_line), ma60: sl(d.ma60),
    up_rail: sl(d.up_rail), dn_rail: sl(d.dn_rail), c1_marks: shiftMarks(d.c1_marks),
    c2_bars: sl(d.c2_bars), c2_ma: sl(d.c2_ma), c2_marks: shiftMarks(d.c2_marks),
    l_rows: Array.isArray(d.l_rows) ? d.l_rows.map(row => sl(row)) : [],
    c4_pos: sl(d.c4_pos), c4_neg: sl(d.c4_neg), squeeze: sl(d.squeeze), c4_er: sl(d.c4_er),
  };
}

function buildQuadChartOpt(key, dRaw, isZoomed) {
  const d = isZoomed ? dRaw : sliceQuadChart(dRaw, 42);
  const fs = isZoomed ? 11 : 9.5, mfs = isZoomed ? 12 : 10;
  const grid = isZoomed ? { left: 48, right: 14, top: 18, bottom: 26 } : { left: 38, right: 8, top: 12, bottom: 18 };
  if (key === "c1") {
    const ser = [
      {
        name: "日线", type: "candlestick", z: 6, data: d.ohlc,
        itemStyle: { color: "#ff3b30", color0: "#00e676", borderColor: "#ff3b30", borderColor0: "#00e676" },
        markPoint: { symbol: "circle", symbolSize: 1, z: 10, data: (d.c1_marks || []).map(m => ({ coord: [m[0], m[1]], value: toCnChartMark(m[2]), label: { show: true, formatter: toCnChartMark(m[2]), color: m[3] || "#ffe082", fontSize: isZoomed ? 13 : 11.5, fontWeight: "900", textBorderColor: "#06080e", textBorderWidth: 2.5, position: m[4] === "low" ? "bottom" : "top", distance: 4 } })) },
      },
      { name: "五日线", type: "line", data: d.ma5, showSymbol: false, lineStyle: { width: 1, color: "rgba(255,255,255,0.75)" } },
      { name: "生命线", type: "line", data: d.life, showSymbol: false, lineStyle: { width: 1.8, color: "#ffd60a" } },
      { name: "破防线", type: "line", data: d.brk_line, showSymbol: false, lineStyle: { width: 1.2, type: "dashed", color: "#00d966" } },
      { name: "六十日线", type: "line", data: d.ma60, showSymbol: false, lineStyle: { width: 1.1, type: "dotted", color: "#94a3b8" } },
    ];
    if (isZoomed) {
      ser.push({ name: "上轨", type: "line", data: d.up_rail, showSymbol: false, lineStyle: { width: 1, type: "dotted", color: "#fb923c" } });
      ser.push({ name: "下轨", type: "line", data: d.dn_rail, showSymbol: false, lineStyle: { width: 1, type: "dotted", color: "#38bdf8" } });
    }
    return { backgroundColor: "#0b0e14", animation: false, grid, tooltip: isZoomed ? { trigger: "axis", confine: true } : { show: false }, xAxis: { type: "category", data: d.dates, axisLabel: { color: "#94a3b8", fontSize: fs } }, yAxis: { scale: true, splitLine: { lineStyle: { color: "#1b2230" } }, axisLabel: { color: "#94a3b8", fontSize: fs } }, series: ser };
  }
  if (key === "c4") {
    const ser = [
      { name: "积极信号", type: "bar", stack: "r", data: d.c4_pos, label: { show: true, position: "top", formatter: p => (p.data && p.data.lbl) ? toCnChartMark(p.data.lbl) : "", color: "#ffe082", textBorderColor: "#06080e", textBorderWidth: 2, fontSize: mfs, fontWeight: "bold" } },
      { name: "风控排雷", type: "bar", stack: "r", data: d.c4_neg, label: { show: true, position: "bottom", formatter: p => (p.data && p.data.lbl) ? toCnChartMark(p.data.lbl) : "", color: "#22e58b", textBorderColor: "#06080e", textBorderWidth: 2, fontSize: mfs, fontWeight: "bold" } },
      { name: "缩量压紧", type: "scatter", symbolSize: isZoomed ? 6 : 4.5, data: (d.squeeze || []).map((v, i) => v ? [i, 0] : null).filter(Boolean), itemStyle: { color: "#ffd60a" } },
    ];
    if (Array.isArray(d.c4_er) && d.c4_er.length) ser.push({ name: "趋势效率", type: "line", data: d.c4_er, showSymbol: false, smooth: true, lineStyle: { width: 1.6, color: "#a855f7" } });
    return { backgroundColor: "#0b0e14", animation: false, grid, tooltip: isZoomed ? { trigger: "axis", confine: true } : { show: false }, xAxis: { type: "category", data: d.dates, axisLabel: { color: "#94a3b8", fontSize: fs } }, yAxis: { min: -7, max: 7, splitLine: { lineStyle: { color: "#1b2230" } }, axisLabel: { show: false } }, series: ser };
  }
  if (key === "c2") {
    return {
      backgroundColor: "#0b0e14", animation: false, grid, tooltip: isZoomed ? { trigger: "axis", confine: true } : { show: false },
      xAxis: { type: "category", data: d.dates, axisLabel: { color: "#94a3b8", fontSize: fs } },
      yAxis: { splitLine: { lineStyle: { color: "#1b2230" } }, axisLabel: { color: "#94a3b8", fontSize: fs } },
      series: [
        { name: "估算资金流", type: "bar", data: d.c2_bars, markPoint: { symbol: "circle", symbolSize: 1, data: (d.c2_marks || []).map(m => ({ coord: [m[0], m[1]], label: { show: true, formatter: toCnChartMark(m[2]), color: m[3] || "#ffe082", fontSize: isZoomed ? 12.5 : 11, fontWeight: "900", textBorderColor: "#06080e", textBorderWidth: 2 } })) } },
        { name: "资金均线", type: "line", data: d.c2_ma, showSymbol: false, lineStyle: { width: 1.2, type: "dashed", color: "#9ca3af" } },
      ],
    };
  }
  const lNames = ["六拐点", "五动能", "四承接", "三量能", "二多空", "一大势"], lCells = [];
  if (Array.isArray(d.l_rows) && d.l_rows.length === 6) {
    for (let r = 0; r < 6; r++) for (let x = 0; x < d.dates.length; x++) lCells.push({ value: [x, r, 1], itemStyle: { color: d.l_rows[5 - r][x], borderColor: "#0b0e14", borderWidth: 1 } });
  }
  return {
    backgroundColor: "#0b0e14", animation: false,
    grid: isZoomed ? { left: 54, right: 14, top: 10, bottom: 26 } : { left: 42, right: 8, top: 4, bottom: 18 },
    tooltip: isZoomed ? { trigger: "item", confine: true, formatter: p => `${esc(d.dates[p.value[0]] || "")} · ${esc(lNames[p.value[1]] || "")}` } : { show: false },
    xAxis: { type: "category", data: d.dates, axisLabel: { color: "#94a3b8", fontSize: fs } },
    yAxis: { type: "category", data: lNames, axisLabel: { color: "#cbd5e1", fontSize: fs } },
    series: [{ type: "heatmap", data: lCells }],
  };
}

function sliceSys2Chart(d, keepN) {
  if (!d || !Array.isArray(d.dates) || d.dates.length <= keepN) return d;
  const off = d.dates.length - keepN;
  const sl = arr => Array.isArray(arr) ? arr.slice(off) : [];
  return Object.assign({}, d, {
    dates: sl(d.dates), ohlc: sl(d.ohlc), ma5: sl(d.ma5), ma10: sl(d.ma10), ma20: sl(d.ma20), ma60: sl(d.ma60),
    marks: (d.marks || []).filter(m => m[0] >= off).map(m => [m[0] - off, ...m.slice(1)]),
    win_chip: sl(d.win_chip), ov_ratio: sl(d.ov_ratio), udv10: sl(d.udv10),
    vol_bars: sl(d.vol_bars), mv5: sl(d.mv5), mv20: sl(d.mv20),
  });
}

function buildSys2ChartOpt(key, dRaw, isZoomed) {
  const d = isZoomed ? dRaw : sliceSys2Chart(dRaw, 42);
  const fs = isZoomed ? 11 : 9.5, mfs = isZoomed ? 12 : 10;
  const grid = isZoomed ? { left: 48, right: 14, top: 18, bottom: 26 } : { left: 38, right: 8, top: 12, bottom: 18 };
  if (key === "s2_k") {
    const ml = [];
    if (Number(d.buy_line) > 0) ml.push({ yAxis: d.buy_line, lineStyle: { color: "#22c55e", type: "dashed", width: 1.2 }, label: { show: isZoomed, formatter: `买/警戒 ${Number(d.buy_line).toFixed(2)}`, color: "#4ade80", fontSize: 10 } });
    if (Number(d.stop_line) > 0) ml.push({ yAxis: d.stop_line, lineStyle: { color: "#ef4444", type: "dashed", width: 1.2 }, label: { show: isZoomed, formatter: `硬止损 ${Number(d.stop_line).toFixed(2)}`, color: "#f87171", fontSize: 10 } });
    return {
      backgroundColor: "#0b0e14", animation: false, grid, tooltip: isZoomed ? { trigger: "axis", confine: true } : { show: false },
      xAxis: { type: "category", data: d.dates, axisLabel: { color: "#94a3b8", fontSize: fs } },
      yAxis: { scale: true, splitLine: { lineStyle: { color: "#1b2230" } }, axisLabel: { color: "#94a3b8", fontSize: fs } },
      series: [
        {
          name: "日线", type: "candlestick", data: d.ohlc,
          itemStyle: { color: "#ff3b30", color0: "#00e676", borderColor: "#ff3b30", borderColor0: "#00e676" },
          markPoint: { symbol: "circle", symbolSize: 1, z: 10, data: (d.marks || []).map(m => ({ coord: [m[0], m[1]], value: toCnChartMark(m[2]), label: { show: true, formatter: toCnChartMark(m[2]), color: m[3] || "#ffe082", fontSize: isZoomed ? 13 : 11.5, fontWeight: "900", textBorderColor: "#06080e", textBorderWidth: 2.5, position: "bottom", distance: 4 } })) },
          markLine: { silent: true, symbol: "none", data: ml },
        },
        { name: "五日线", type: "line", data: d.ma5, showSymbol: false, lineStyle: { width: 1, color: "#e2e8f0" } },
        { name: "十日线", type: "line", data: d.ma10, showSymbol: false, lineStyle: { width: 1.8, color: "#facc15" } },
        { name: "二十日线", type: "line", data: d.ma20, showSymbol: false, lineStyle: { width: 1.2, color: "#38bdf8" } },
        { name: "六十日线", type: "line", data: d.ma60, showSymbol: false, lineStyle: { width: 1.1, type: "dotted", color: "#94a3b8" } },
      ],
    };
  }
  if (key === "s2_chip") {
    return {
      backgroundColor: "#0b0e14", animation: false, grid, tooltip: isZoomed ? { trigger: "axis", confine: true } : { show: false },
      xAxis: { type: "category", data: d.dates, axisLabel: { color: "#94a3b8", fontSize: fs } },
      yAxis: { min: 0, max: 100, splitLine: { lineStyle: { color: "#1b2230" } }, axisLabel: { color: "#94a3b8", fontSize: fs, formatter: "{value}%" } },
      series: [
        { name: "六十日获利盘", type: "line", data: d.win_chip, showSymbol: false, lineStyle: { width: 1.8, color: "#f87171" } },
        { name: "上方套牢压顶", type: "line", data: d.ov_ratio, showSymbol: false, lineStyle: { width: 1.8, color: "#4ade80" }, markLine: { silent: true, symbol: "none", lineStyle: { color: "#facc15", type: "dashed" }, data: [{ yAxis: 15 }] } },
      ],
    };
  }
  if (key === "s2_udv") {
    return {
      backgroundColor: "#0b0e14", animation: false, grid, tooltip: isZoomed ? { trigger: "axis", confine: true } : { show: false },
      xAxis: { type: "category", data: d.dates, axisLabel: { color: "#94a3b8", fontSize: fs } },
      yAxis: { splitLine: { lineStyle: { color: "#1b2230" } }, axisLabel: { color: "#94a3b8", fontSize: fs } },
      series: [
        { name: "十日吸筹量比", type: "bar", data: (d.udv10 || []).map(v => ({ value: v, itemStyle: { color: Number(v) >= 1.2 ? "#38bdf8" : "#475569" } })), markLine: { silent: true, symbol: "none", lineStyle: { color: "#facc15", type: "dashed" }, data: [{ yAxis: 1.2 }] } },
      ],
    };
  }
  return {
    backgroundColor: "#0b0e14", animation: false, grid, tooltip: isZoomed ? { trigger: "axis", confine: true } : { show: false },
    xAxis: { type: "category", data: d.dates, axisLabel: { color: "#94a3b8", fontSize: fs } },
    yAxis: { splitLine: { lineStyle: { color: "#1b2230" } }, axisLabel: { color: "#94a3b8", fontSize: fs } },
    series: [
      { name: "成交量", type: "bar", data: d.vol_bars },
      { name: "五日均量", type: "line", data: d.mv5, showSymbol: false, lineStyle: { width: 1.3, color: "#facc15" } },
      { name: "二十日均量", type: "line", data: d.mv20, showSymbol: false, lineStyle: { width: 1.2, color: "#a855f7" } },
    ],
  };
}

function buildChipProfileOption(cp, isZoomed) {
  const bars = Array.isArray(cp.bars) ? cp.bars : [];
  const yLabels = bars.map(b => Number(b.px || 0).toFixed(2));
  const dataArr = bars.map(b => ({
    value: Number(b.pct || 0),
    itemStyle: {
      color: b.kind === "win" ? "rgba(239,68,68,0.82)" : "rgba(100,116,139,0.72)",
      borderRadius: [0, 3, 3, 0],
    },
  }));
  const findClosestIdx = targetPx => {
    if (!bars.length || !(targetPx > 0)) return -1;
    let bestI = 0, bestD = 999999;
    bars.forEach((b, idx) => { const d = Math.abs(Number(b.px) - targetPx); if (d < bestD) { bestD = d; bestI = idx; } });
    return bestI;
  };
  const mLines = [];
  const iCur = findClosestIdx(cp.cur_px);
  if (iCur >= 0) mLines.push({ yAxis: iCur, lineStyle: { color: "#facc15", width: 1.8, type: "solid" }, label: { show: true, formatter: `现 ${Number(cp.cur_px).toFixed(2)}`, color: "#0f172a", backgroundColor: "#facc15", padding: [1, 4], borderRadius: 3, fontSize: isZoomed ? 11 : 9.5, position: "insideEndTop" } });
  const iPeak = findClosestIdx(cp.main_peak_px);
  if (iPeak >= 0 && iPeak !== iCur) mLines.push({ yAxis: iPeak, lineStyle: { color: "#38bdf8", width: 1.3, type: "dashed" }, label: { show: true, formatter: `主峰 ${Number(cp.main_peak_px).toFixed(2)}`, color: "#38bdf8", fontSize: isZoomed ? 10.5 : 9, position: "insideEndBottom" } });
  const iRes = findClosestIdx(cp.first_res_px);
  if (iRes >= 0 && Math.abs(iRes - iCur) >= 2) mLines.push({ yAxis: iRes, lineStyle: { color: "#f87171", width: 1.2, type: "dotted" }, label: { show: isZoomed, formatter: `第一强压 ${Number(cp.first_res_px).toFixed(2)}`, color: "#f87171", fontSize: 10, position: "insideStartTop" } });
  const fs = isZoomed ? 11 : 9.2;
  return {
    backgroundColor: "#0b0e14", animation: false,
    grid: isZoomed ? { left: 56, right: 20, top: 18, bottom: 24 } : { left: 44, right: 12, top: 10, bottom: 16 },
    tooltip: isZoomed ? { trigger: "axis", axisPointer: { type: "shadow" }, formatter: p => (p && p[0]) ? `价位 ${p[0].name} 元<br>筹码占比：<b>${p[0].value}%</b>` : "" } : { show: false },
    xAxis: { type: "value", splitLine: { lineStyle: { color: "#1b2230" } }, axisLabel: { color: "#94a3b8", fontSize: fs, formatter: "{value}%" } },
    yAxis: { type: "category", data: yLabels, axisLabel: { color: "#cbd5e1", fontSize: fs, interval: isZoomed ? 1 : 3 } },
    series: [{
      name: "筹码占比", type: "bar", data: dataArr, barWidth: "74%",
      markLine: { silent: true, symbol: "none", data: mLines },
    }],
  };
}

function buildDeepAuditSectionHtml(da, rCtx) {
  if (!da) return "";
  const tone = da.pull_tone || "warn";
  const ov = Number(da.ov_2_12_pct != null ? da.ov_2_12_pct : 15);
  const win = Number(da.winner != null ? da.winner : 50);
  const sup = Number(da.sup_0_10_pct != null ? da.sup_0_10_pct : 30);
  const resPx = Number(da.first_res_px || 0);
  const supPx = Number(da.first_sup_px || 0);
  const pkPx = Number(da.main_peak_px || 0);
  const isZt = Boolean(rCtx && (rCtx.is_zt || Number(rCtx.change_pct || 0) >= 9.5));
  const lwRed = Boolean(rCtx && rCtx.lw_3layer && rCtx.lw_3layer.has_lw && rCtx.lw_3layer.tier === "red");

  const lineTop = ov <= 8
    ? `上面几乎空了（没多少套牢盘挡路），主力真想拉的话很轻松${resPx > 0 ? `，往上先看 ${resPx.toFixed(2)} 附近` : ""}。`
    : (ov <= 16
      ? `上方抛压不算重，拉升阻力可控${resPx > 0 ? `，第一道坎在 ${resPx.toFixed(2)} 附近` : ""}。`
      : `头顶压了不少套牢筹码，拉到 ${resPx > 0 ? resPx.toFixed(2) : "上方"} 一带容易遇到解套盘砸下来。`);

  const lineBot = win >= 85
    ? `下面几乎全是赚钱的筹码${pkPx > 0 ? `（主力成本多在 ${pkPx.toFixed(2)} 一带）` : ""}，大家手里都赚着钱，筹码很活跃。`
    : (sup >= 35
      ? `脚下承接筹码堆得比较厚实${supPx > 0 ? `（重点支撑看 ${supPx.toFixed(2)} 附近）` : ""}，回调时有人托底。`
      : `脚下承接筹码偏薄，一旦跌破 ${supPx > 0 ? supPx.toFixed(2) : "下方支撑"} 容易没人接盘。`);

  let lineGuard = "";
  if (lwRed) {
    lineGuard = "老王资金已经亮出逃红灯，明天严防主力借冲高出货，绝不盲目接飞刀。";
  } else if (isZt || win >= 88) {
    lineGuard = "今天涨得猛、下面赚钱的人太多，明天一旦冲不动，要防着大家一起获利砸盘，不追高、等回踩。";
  } else if (ov >= 22) {
    lineGuard = `冲到 ${resPx > 0 ? resPx.toFixed(2) : "前高"} 附近如果放量冲不过，要防冲高回落；跌破止损线果断离场。`;
  } else {
    lineGuard = `重点盯住 ${supPx > 0 ? supPx.toFixed(2) : "脚下支撑"} 不能有效跌破，企稳放量才更有把握。`;
  }

  return `
    <div class="chip-audit-card ${esc(tone)}">
      <div class="ca-head">
        <div class="ca-title">📊 筹码分布图与大白话体检（左图原样看形 · 右字 3 句看懂）</div>
        <div class="ca-badges">
          <span class="ca-pill ${esc(tone)}">${esc(da.pull_grade || "综合评估")}</span>
        </div>
      </div>
      <div class="ca-grid">
        <div class="ca-chart-box" id="chipPaneBox">
          <div class="pane-hd">
            <div class="pane-t" style="color:#facc15;">📊 筹码峰分布（红=赚钱筹码 / 灰蓝=套牢筹码）</div>
            <span class="pane-z" data-html2canvas-ignore="true">🔍放大</span>
          </div>
          <div id="chChip" class="c-chip"></div>
          <div class="pane-bot">主力成本峰 ${pkPx.toFixed(2)} ｜ 密集区 ${Number(da.chip70_lo || 0).toFixed(2)}~${Number(da.chip70_hi || 0).toFixed(2)}</div>
        </div>
        <div class="ca-plain-list">
          <div class="ca-plain-row"><b class="pl">🧱 上面有没有拦路虎</b>${esc(lineTop)}</div>
          <div class="ca-plain-row"><b class="pl g">💰 下面赚钱的多不多</b>${esc(lineBot)}</div>
          <div class="ca-plain-row"><b class="pl r">🛡️ 明天重点防什么</b>${esc(lineGuard)}</div>
          <details class="ca-raw-fold" data-html2canvas-ignore="true">
            <summary><span>查看原始筹码数据与百分比</span><span>展开 ▾</span></summary>
            <div class="ca-raw-body">
              <div class="ca-row"><b class="lbl">📦 筹码位置</b>${esc(da.chip_text || "-")}</div>
              <div class="ca-row"><b class="lbl p">🧱 压力支撑</b>${esc(da.pressure_text || "-")}</div>
              <div class="ca-row"><b class="lbl e">🚀 易拉依据</b>${esc(da.ease_text || "-")}</div>
              <div class="ca-row"><b class="lbl z">🎯 买卖禁区</b>${esc(da.zone_text || "-")}</div>
            </div>
          </details>
        </div>
      </div>
    </div>
  `;
}

function openZoomChart(chartKey, title, sub, bot) {
  if (typeof echarts === "undefined") return;
  const r = (STATE.rows || []).find(x => String(x.code).trim() === OPEN_CODE);
  if (!r) return;
  const card = OPEN_VIEW_SYS === "sys2" ? (r.sys2_card || {}) : (r.sys1_card || {});
  const ch = CHARTS_MAP[OPEN_CODE];
  let opt = null;
  if (chartKey === "fs") {
    const fsData = INTRADAY_CACHE[OPEN_CODE] && INTRADAY_CACHE[OPEN_CODE].data;
    if (!fsData) return;
    opt = buildIntradayOption(fsData, card.ruler, true);
  } else if (chartKey === "d10") {
    const md = (MULTIDAY_CACHE[`${OPEN_CODE}_10`] && MULTIDAY_CACHE[`${OPEN_CODE}_10`].data) || (MULTIDAY_CACHE[`${OPEN_CODE}_5`] && MULTIDAY_CACHE[`${OPEN_CODE}_5`].data);
    if (!md) return;
    opt = buildMultiDayOption(md, card.ruler, true);
  } else if (chartKey === "chip") {
    if (!ch || !ch.chip_profile) return;
    opt = buildChipProfileOption(ch.chip_profile, true);
  } else if (chartKey === "dk") {
    if (OPEN_VIEW_SYS === "sys2") {
      if (!ch || !ch.sys2_chart) return;
      opt = buildSys2ChartOpt("s2_k", ch.sys2_chart, true);
    } else {
      if (!ch) return;
      opt = buildQuadChartOpt("c1", ch, true);
    }
  } else if (chartKey.startsWith("s2_")) {
    if (!ch || !ch.sys2_chart) return;
    opt = buildSys2ChartOpt(chartKey, ch.sys2_chart, true);
  } else {
    if (!ch) return;
    opt = buildQuadChartOpt(chartKey, ch, true);
  }
  document.getElementById("zoomTitle").textContent = `${r.name}(${OPEN_CODE}) · ${title}`;
  document.getElementById("zoomSub").textContent = sub || "";
  document.getElementById("zoomBot").textContent = bot || "";
  document.getElementById("zoomModal").classList.add("show");
  if (ZOOM_INST) { try { ZOOM_INST.dispose(); } catch (_) {} }
  ZOOM_INST = echarts.init(document.getElementById("chZoom"));
  ZOOM_INST.setOption(opt);
}

async function renderTopChartTab(tabKey, forceFetch = false) {
  OPEN_TOP_TAB = tabKey || "fs";
  const c = OPEN_CODE;
  const mySeq = MODAL_OPEN_SEQ;
  const r = (STATE.rows || []).find(x => String(x.code).trim() === c);
  if (!r) return;
  const card = (OPEN_VIEW_SYS === "sys2" ? r.sys2_card : r.sys1_card) || {};

  if (OPEN_TOP_TAB === "d5") OPEN_TOP_TAB = "d10";
  ["fs", "d10", "dk"].forEach(k => {
    const b = document.getElementById(`tchTab_${k}`);
    if (b) b.classList.toggle("active", OPEN_TOP_TAB === k);
  });

  const tEl = document.getElementById("fsTitle");
  const dom = document.getElementById("chFs");
  const pane = document.getElementById("fsPaneBox");
  if (!dom || typeof echarts === "undefined") return;
  if (INTRADAY_INST) { try { INTRADAY_INST.dispose(); } catch (_) {} INTRADAY_INST = null; }

  if (OPEN_TOP_TAB === "fs") {
    if (tEl) tEl.textContent = "⚡ 主图 · 今日实时分时（加载中…）";
    const fsData = await fetchIntradayData(c, forceFetch);
    if (mySeq !== MODAL_OPEN_SEQ || OPEN_CODE !== c || OPEN_TOP_TAB !== "fs") return;
    if (!fsData) {
      if (tEl) tEl.textContent = "⚡ 主图 · 今日实时分时（暂未获取到分时数据）";
      return;
    }
    const chgFs = ((fsData.lastPx - fsData.preClose) / fsData.preClose * 100).toFixed(2);
    const titleStr = `⚡ 今日分时（${fsData.lastHm} 现 ${fsData.lastPx.toFixed(2)} / ${chgFs >= 0 ? "+" : ""}${chgFs}% · 均价 ${fsData.lastAvg.toFixed(2)}）`;
    if (tEl) tEl.textContent = titleStr;
    INTRADAY_INST = echarts.init(dom);
    INTRADAY_INST.setOption(buildIntradayOption(fsData, card.ruler, false));
    if (pane) pane.onclick = () => openZoomChart("fs", "今日实时分时图", titleStr, "红线=水上 / 绿线=水下 / 黄线=分时均价 / 虚线=昨收");
    return;
  }

  if (OPEN_TOP_TAB === "d10") {
    if (tEl) tEl.textContent = "🌊 正在加载十日连续曲线（连贯折线与每日均价）…";
    const md = await fetchMultiDay10Data(c, forceFetch);
    if (mySeq !== MODAL_OPEN_SEQ || OPEN_CODE !== c || OPEN_TOP_TAB !== "d10") return;
    if (!md) {
      if (tEl) tEl.textContent = "🌊 十日连续曲线暂未获取到数据，请点原地秒刷重试";
      return;
    }
    const firstD = md.dayStarts.length ? md.dayStarts[0].day : "";
    const lastD = md.dayStarts.length ? md.dayStarts[md.dayStarts.length - 1].day : "";
    const titleStr = `🌊 ${md.modeLabel}（${firstD} ~ ${lastD} · 白线连续价 / 黄线日内均价）`;
    if (tEl) tEl.textContent = titleStr;
    INTRADAY_INST = echarts.init(dom);
    INTRADAY_INST.setOption(buildMultiDayOption(md, card.ruler, false));
    if (pane) pane.onclick = () => openZoomChart("d10", `${md.days}日连续分时曲线图`, titleStr, "白线=连续分时价格曲线 / 黄线=每日实时均价线 / 竖虚线=交易日分隔 / 底部=成交量");
    return;
  }

  // OPEN_TOP_TAB === "dk"（全宽大号日K）
  await ensureChartsLoaded(false);
  if (mySeq !== MODAL_OPEN_SEQ || OPEN_CODE !== c || OPEN_TOP_TAB !== "dk") return;
  const ch = CHARTS_MAP[c];
  if (!ch) {
    if (tEl) tEl.textContent = "🕯️ 日线主图加载中…";
    return;
  }
  if (OPEN_VIEW_SYS === "sys2" && ch.sys2_chart) {
    const s2c = ch.sys2_chart;
    const titleStr = `🕯️ 全宽日线 · 首板与起爆（${s2c.cond_cn || "首板起爆"} · 买/警戒 ${Number(s2c.buy_line || 0).toFixed(2)} / 硬损 ${Number(s2c.stop_line || 0).toFixed(2)}）`;
    if (tEl) tEl.textContent = titleStr;
    INTRADAY_INST = echarts.init(dom);
    INTRADAY_INST.setOption(buildSys2ChartOpt("s2_k", s2c, false));
    if (pane) pane.onclick = () => openZoomChart("dk", "首板与起爆全宽日K", titleStr, "黄线十日均线 · 绿虚线警戒买位 · 红虚线硬止损");
  } else {
    const titleStr = `🕯️ 全宽日线 · 四核波段（${r.c1_cmd || "完整汉字标志：启/底/突/攻/推/吸/落/破"}）`;
    if (tEl) tEl.textContent = titleStr;
    INTRADAY_INST = echarts.init(dom);
    INTRADAY_INST.setOption(buildQuadChartOpt("c1", ch, false));
    if (pane) pane.onclick = () => openZoomChart("dk", "四核波段全宽日K", titleStr, "黄线生命线 · 虚线六十日线 · 纯汉字信号标注");
  }
}



async function hydrateMissingDiagRowsSilent() {
  const miss = (STATE.rows || []).filter(r => isDiagStudioRow(r) && (!r.diag_6d || !r.deep_audit || r.need_calc));
  if (!miss.length) return;
  await Promise.all(miss.slice(0, 8).map(r => hydrateStockLocalFast(r.code, false).catch(() => null)));
  if (!isModalOrInputBusy()) renderAll();
  else PENDING_BG_REDRAW = true;
}

function buildDetailNavBarHtml(code) {
  if (!Array.isArray(DETAIL_NAV_CODES) || DETAIL_NAV_CODES.length < 2) return "";
  const idx = DETAIL_NAV_CODES.indexOf(String(code).trim());
  if (idx < 0) return "";
  const prevC = idx > 0 ? DETAIL_NAV_CODES[idx - 1] : "";
  const nextC = idx < DETAIL_NAV_CODES.length - 1 ? DETAIL_NAV_CODES[idx + 1] : "";
  const getNm = c => {
    const f = (STATE.rows || []).find(x => String(x.code).trim() === c);
    return f ? f.name : c;
  };
  return `
    <div class="detail-nav-bar show" data-html2canvas-ignore="true">
      <button type="button" class="dnav-btn" ${prevC ? "" : "disabled"} onclick="stepDetailStock(-1)">⬅ ${prevC ? esc(getNm(prevC)) : "已到第一只"}</button>
      <div class="dnav-mid num">连翻 ${idx + 1} / ${DETAIL_NAV_CODES.length}</div>
      <button type="button" class="dnav-btn" ${nextC ? "" : "disabled"} onclick="stepDetailStock(1)">${nextC ? esc(getNm(nextC)) : "已到最后一只"} ➡</button>
    </div>
  `;
}

function stepDetailStock(delta) {
  if (!OPEN_CODE || !Array.isArray(DETAIL_NAV_CODES) || DETAIL_NAV_CODES.length < 2) return;
  const idx = DETAIL_NAV_CODES.indexOf(OPEN_CODE);
  if (idx < 0) return;
  const nxt = idx + delta;
  if (nxt < 0 || nxt >= DETAIL_NAV_CODES.length) return;
  openStockDetail(DETAIL_NAV_CODES[nxt], OPEN_VIEW_SYS, { forceDiagMode: ACTIVE_ROOM === "diag" });
}

function isDiagStandaloneStock(r) {
  if (!r) return false;
  if (isHolding(r)) return false;
  if (r.sys1_active || r.sys2_active) return false;
  return r.source === "manual" || r.source === "smart" || r.group === "一键智选" || r.pool_type === "DIAG";
}

function humanizeDimRedReason(dim) {
  if (!dim) return "";
  const k = String(dim.k || "");
  if (k === "pos") return "当前位置偏高，追高性价比差";
  if (k === "chip") return "头顶套牢压顶太近，往上空间偏窄";
  if (k === "trend") return "周线或短线走势偏弱，还没走稳";
  if (k === "vol") return "近期量价配合一般，吸筹力度不足";
  if (k === "lw") return "老王明暗盘主力资金偏弱或出逃";
  if (k === "fund") return "基本面存在亏损或弱势板块拖累";
  return `${dim.name}偏弱`;
}

// 统一三套评价系统的「最顶部 3 秒大白话操作决策卡」（严守：涨停锁死别追 + 红灯一票否决绝不亮绿牌）
function buildPlainDecisionCardHtml(r, viewSys, isStandaloneDiag, ruler) {
  const card = (viewSys === "sys2" ? r.sys2_card : r.sys1_card) || {};
  const lw3 = r.lw_3layer || {};
  const da = r.deep_audit || {};
  const d6 = r.diag_6d || null;
  const px = Number(r.price || 0);
  const chg = Number(r.change_pct || 0);
  const isH = isHolding(r);
  const isZt = Boolean(r.is_zt) || chg >= 9.5;
  const hasLw = Boolean(lw3.has_lw);
  const lwRed = hasLw && lw3.tier === "red";
  const lwYellow = hasLw && lw3.tier === "yellow";
  const fatalBad = Boolean(r.has_fatal_risk || r.is_loss);
  const isReject = card.status === "REJECT";
  const isMacroLock = (!isStandaloneDiag) && (
    card.status === "MACRO_LOCK"
    || (viewSys === "sys1" && STATE.g3_gate && STATE.g3_gate.allow_open === false)
    || (viewSys === "sys2" && STATE.sys2_gate && (card.cond_id === "COND_F01_VCP" ? !STATE.sys2_gate.f01_gate_ok : !STATE.sys2_gate.f05_gate_ok))
  );
  const waitLw = (!isStandaloneDiag) && card.status === "WAIT_LW";

  // 汇总全部红灯项（任何一条亮起都将一票否决顶部“直接买”绿牌）
  const redAlerts = [];
  if (fatalBad) redAlerts.push(r.is_loss ? "公司业绩亏损，踩中主板排雷红线" : "触发风控排雷硬伤");
  if (lwRed) redAlerts.push(lw3.veto_reason || "老王明暗盘显示主力出逃或明拉暗砸");
  if (isZt) redAlerts.push("今天已经封涨停，买不进也别排板追高");
  if (isMacroLock) {
    const lr = (viewSys === "sys1" && STATE.g3_gate && Array.isArray(STATE.g3_gate.lock_reasons) && STATE.g3_gate.lock_reasons.length)
      ? STATE.g3_gate.lock_reasons.join("、").replace(/MA3\s*/g, "3日均")
      : "大盘环境或周五安全带关闭";
    redAlerts.push(`今日大盘总闸暂锁（${lr}）`);
  }
  const d6Dims = (d6 && Array.isArray(d6.dims)) ? d6.dims : [];
  const d6Reds = d6Dims.filter(it => Number(it.max || 1) > 0 && (Number(it.sc || 0) / Number(it.max || 1)) <= 0.35);
  if (isStandaloneDiag && d6Reds.length) {
    d6Reds.forEach(rd => {
      const msg = humanizeDimRedReason(rd);
      if (msg && !redAlerts.some(x => x.includes(msg.slice(0, 6)))) redAlerts.push(msg);
    });
  } else if (Number(da.ov_2_12_pct || 0) >= 25 || (da.rr_space != null && Number(da.rr_space) < 0.9)) {
    redAlerts.push("头顶套牢压顶太近，眼下追高空间太窄");
  }

  // 1) 没仓位大白话结论
  let noPosTxt = "", noPosCls = "warn", cardTone = "warn";
  const posCalc = (!isH && card.show_position) ? calcSharesLine(r, viewSys) : "";
  if (fatalBad || lwRed || isReject) {
    noPosTxt = "🔴 直接放弃，别买（硬伤或主力暗盘出逃）";
    noPosCls = "stop"; cardTone = "stop";
  } else if (isZt) {
    noPosTxt = "🟡 好票，但今天涨停别去追（等明天回踩再看）";
    noPosCls = "warn"; cardTone = "warn";
  } else if (isMacroLock) {
    noPosTxt = "🟡 票不错，但今天大盘亮红灯先忍住（等暖盘再吸）";
    noPosCls = "warn"; cardTone = "warn";
  } else if (waitLw) {
    noPosTxt = "🟡 底子不错，先点「⚡ 一键更新老王」验主力再动手";
    noPosCls = "warn"; cardTone = "warn";
  } else if (redAlerts.length > 0) {
    const d6Tot = d6 ? Number(d6.total || 0) : 60;
    if (isStandaloneDiag && d6Tot < 50) {
      noPosTxt = "🔴 综合偏弱，今天先观望别下手";
      noPosCls = "stop"; cardTone = "stop";
    } else {
      noPosTxt = "🟡 好票，但现在有红灯提醒（别追高，等回踩再买）";
      noPosCls = "warn"; cardTone = "warn";
    }
  } else if (isStandaloneDiag) {
    const d6Tot = d6 ? Number(d6.total || 0) : 60;
    if (d6Tot >= 72 && hasLw) {
      noPosTxt = "🟢 质地和主力都不错，回踩下方绿色区间企稳可轻仓试探";
      noPosCls = "good"; cardTone = "buy";
    } else if (d6Tot >= 60) {
      noPosTxt = hasLw ? "🟡 整体尚可，不追高、等回踩支撑附近再找机会" : "🟡 走势还不错，建议先验老王暗盘，回踩绿色区再考虑";
      noPosCls = "warn"; cardTone = "warn";
    } else {
      noPosTxt = "🔴 综合一般偏弱，宁可错过也别勉强下单";
      noPosCls = "stop"; cardTone = "stop";
    }
  } else if (card.status === "BUY_TRIGGER" || card.status === "T1_WAIT_DIP") {
    noPosTxt = `🟢 合规可低吸：等回踩下方绿色区企稳动手${posCalc ? `（${posCalc}）` : ""}`;
    noPosCls = "good"; cardTone = "buy";
  } else if (card.status === "T0_TAIL_WATCH") {
    noPosTxt = `🟢 尾盘观察：14:35后稳在均价线上可轻仓介入${posCalc ? `（${posCalc}）` : ""}`;
    noPosCls = "good"; cardTone = "buy";
  } else if (card.status === "T0_READY") {
    noPosTxt = `🟡 今日新过关，按纪律等明天早盘回踩绿色区低吸${posCalc ? `（${posCalc}）` : ""}`;
    noPosCls = "warn"; cardTone = "warn";
  } else {
    noPosTxt = "🟡 暂未到标准买点，先放着观察，不追高";
    noPosCls = "warn"; cardTone = "warn";
  }

  // 2) 有仓位大白话结论
  let hasPosTxt = "", hasPosCls = "good";
  const hc = Number(r.hold_cost || 0);
  const pnl = (isH && hc > 0 && px > 0) ? ((px - hc) / hc * 100.0) : null;
  const halfPx = Number(r.hold_half_sell_px || 0);
  if (fatalBad || lwRed) {
    hasPosTxt = "🔴 主力暗盘出逃或有硬伤，趁反抽抓紧减仓，破止损线立刻走";
    hasPosCls = "stop";
  } else if (isZt) {
    hasPosTxt = "🟢 封板很稳，先安心拿着别卖飞";
    hasPosCls = "good";
  } else if (isH && pnl !== null) {
    const hardLim = (r.hold_strategy_id === "sys2_v193" && r.exit_profile && r.exit_profile.cond_id === "COND_F01_VCP") ? -6.5 : (r.hold_strategy_id === "sys2_v193" ? -5.2 : -4.5);
    if (pnl <= hardLim) { hasPosTxt = `🔴 已跌破硬止损线（浮亏 ${pnl.toFixed(1)}%），严守纪律立刻认错走`; hasPosCls = "stop"; }
    else if (halfPx > 0 && pnl <= 0.3) { hasPosTxt = "🟠 已回踩保本成本线，清掉余半绝不把盈利变亏损"; hasPosCls = "warn"; }
    else if (halfPx <= 0 && pnl >= 3.0) { hasPosTxt = `🎯 已赚 +${pnl.toFixed(1)}%，冲高可先卖一半落袋，余半守成本防卖飞`; hasPosCls = "good"; }
    else if (pnl < -1.8) { hasPosTxt = `🟡 当前浮亏 ${pnl.toFixed(1)}%，紧盯分时均价与下方认错止损线`; hasPosCls = "warn"; }
    else { hasPosTxt = `🟢 持仓走势正常（${pnl >= 0 ? "+" : ""}${pnl.toFixed(1)}%），守好止损线先拿着`; hasPosCls = "good"; }
  } else if (redAlerts.length > 0 && !isMacroLock) {
    hasPosTxt = "🟡 冲到上方压力区若拉不动留意减仓，跌破防守线果断走";
    hasPosCls = "warn";
  } else {
    hasPosTxt = "🟢 只要不破下方认错止损线就先拿着，冲到阻力区再看要不要落袋";
    hasPosCls = "good";
  }

  // 3) 一句话人话
  const ov = Number(da.ov_2_12_pct != null ? da.ov_2_12_pct : 15);
  const chipBrief = ov <= 10 ? "上面几乎没套牢盘挡路" : (ov <= 18 ? "上方抛压不算重" : "头顶套牢阻力偏重");
  const lwBrief = !hasLw ? "还没验老王主力明暗盘" : (lwRed ? "老王显示主力暗盘在偷跑" : (lwYellow ? "老王资金略有分歧" : "老王明暗盘主力真金承接"));
  let oneSentence = "";
  if (lwRed) oneSentence = `图形看着再诱人也别信，${lwBrief}，现在冲进去容易接盘吃套。`;
  else if (isZt) oneSentence = `底子挺硬、${chipBrief}、${lwBrief}；但今天已经涨停拉高了，现在追进去容易帮别人抬轿子。`;
  else if (isMacroLock) oneSentence = `个股本身底子不错（${chipBrief}、${lwBrief}），纯粹是今天大盘环境不给力，先管住手等暖盘。`;
  else if (isStandaloneDiag) oneSentence = `这只自选股${chipBrief}、${lwBrief}；${redAlerts.length ? "眼下有红灯短板，别急着追高，等回踩更有性价比。" : "整体比较健康，按下方价格条逢低盯紧就行。"}`;
  else oneSentence = `本策略信号已到位（${chipBrief}、${lwBrief}）；${noPosCls === "good" ? "按下方绿色低吸价耐心等企稳，破红线认错。" : "先按上方提示把关，切忌情绪化追高。"}`;

  // 4) 记住 3 个价
  const stopV = Number((ruler && ruler.stop_line) || 0);
  const buyV = Number((ruler && (ruler.buy_lo || ruler.buy_hi)) || 0);
  const sellV = Number((ruler && ruler.sell_lo) || 0);
  const threePricesHtml = (stopV > 0 && buyV > 0 && sellV > 0)
    ? `<div class="pdec-prices">记住 3 个价：跌破 <b class="bad">${stopV.toFixed(2)}</b> 认错走 ｜ 回踩 <b class="good">${buyV.toFixed(2)}</b> 附近找机会 ｜ 冲到 <b class="hi">${sellV.toFixed(2)}</b> 附近留意${isStandaloneDiag ? "压力" : "止盈"}</div>`
    : "";

  const sysTag = isStandaloneDiag
    ? "🩺 一键诊股 · 3 秒操作决策"
    : (viewSys === "sys2" ? "🔷 首板与起爆 · 3 秒操作决策" : "🏆 四核波段 · 3 秒操作决策");
  const scoreTxt = isStandaloneDiag
    ? (d6 ? `诊 ${d6.total} / 100 分` : "体检中")
    : (viewSys === "sys2" ? `${Math.round(Number(card.score || 0)) || "-"} 分` : `${Number(card.rank_score ?? r.rank_score ?? 0)} 分`);
  const extraLink = isStandaloneDiag
    ? `<button type="button" class="pill-btn" style="padding:2px 8px;font-size:10.6px;" onclick="openStockDetail('${esc(r.code)}','sys1',{preserveScroll:true,forceStrategyView:true})">看双策略四图 →</button>`
    : "";

  return `
    <div class="pdec-card ${cardTone}">
      <div class="pdec-hd">
        <span class="pdec-badge">${sysTag}</span>
        <div class="pdec-hd-r">
          <span class="pdec-sc">${esc(scoreTxt)}</span>
          ${extraLink}
        </div>
      </div>
      <div class="pdec-acts-grid">
        <div class="pdec-act-box ${noPosCls}">
          <div class="pdec-act-k">没仓位的</div>
          <div class="pdec-act-v">${esc(noPosTxt)}</div>
        </div>
        <div class="pdec-act-box ${hasPosCls}">
          <div class="pdec-act-k">有仓位的</div>
          <div class="pdec-act-v">${esc(hasPosTxt)}</div>
        </div>
      </div>
      <div class="pdec-human"><b>💬 一句话人话：</b>${esc(oneSentence)}</div>
      ${redAlerts.length ? `<div class="pdec-red">⚠️ <b>红灯提醒：</b>${esc(redAlerts.join("；"))}。</div>` : ""}
      ${threePricesHtml}
    </div>
  `;
}

// 中间极简大白话体检摘要 + 折叠查看原始数据与六维具体分数（彻底告别满屏绕口百分比！）
function buildPlainBriefFoldHtml(r, viewSys, isStandaloneDiag, posLine) {
  const card = (viewSys === "sys2" ? r.sys2_card : r.sys1_card) || {};
  const pd = card.plain_diag || {};
  const lw3 = r.lw_3layer || {};
  const d6 = r.diag_6d || null;
  const px = Number(r.price || 0);

  let sumLine = "";
  if (d6 && Array.isArray(d6.dims) && d6.dims.length) {
    const okList = d6.dims.filter(it => (Number(it.sc || 0) / Math.max(Number(it.max || 1), 1)) >= 0.6);
    const badList = d6.dims.filter(it => (Number(it.sc || 0) / Math.max(Number(it.max || 1), 1)) <= 0.35);
    const midCnt = d6.dims.length - okList.length - badList.length;
    const okNames = okList.slice(0, 3).map(x => x.name).join("、");
    const badNames = badList.map(x => `${x.name}偏弱`).join("、");
    sumLine = `📋 体检大白话：6 项里 <b>${okList.length} 项健康</b>${okNames ? `（${okNames}）` : ""}${badList.length ? `，<b>${badList.length} 项亮红灯</b>（${badNames}）` : (midCnt > 0 ? `，${midCnt} 项一般` : "，全部表现稳健")}`;
  } else {
    sumLine = `📋 体检大白话：${esc(card.headline || "点击右侧展开查看详细指标与老王资金记录")}`;
  }

  return `
    <details class="brief-fold">
      <summary>
        <span style="flex:1;min-width:180px;">${sumLine}</span>
        <span class="bf-toggle" data-html2canvas-ignore="true">查看6项详分与原始数据 ▾</span>
      </summary>
      <div class="bf-body">
        ${d6 ? buildDiag6dCardHtml(d6) : ""}
        <div class="split-3-card">
          <div class="s3-row"><span class="s3-lbl">① 价格位置</span><span>${esc((card.ruler && card.ruler.stage) || "查看上方动态价格条")}（现价 <b>${px.toFixed(2)}</b>）</span></div>
          <div class="s3-row"><span class="s3-lbl m">② 主力全天</span><span>${esc(lw3.day_text || "尚未查老王明暗盘（动手前先点上方「⚡ 一键更新老王」）")}${lw3.multi_badge ? ` ｜ 多日：<b>${esc(lw3.multi_badge)}</b>` : ""}</span></div>
          <div class="s3-row"><span class="s3-lbl s">③ 临盘动向</span><span>${esc(lw3.short_text || "隔5~10分钟复验老王即可查看即时承接强弱")}</span></div>
        </div>
        <div class="diag-card ${esc(card.tone || 'wait')}">
          <div class="dc-hd">${esc(card.headline || "个股独立体检")}</div>
          <div class="dc-line"><span class="dc-tag">现状</span>${esc(pd.status_line || "-")}</div>
          <div class="dc-line"><span class="dc-tag m">资金</span>${esc(pd.money_line || "-")}</div>
          <div class="dc-line"><span class="dc-tag a">怎么办</span>${esc(String(pd.action_line || "-").replace(/MA3\s*/g, "3日均"))}${posLine}</div>
        </div>
      </div>
    </details>
  `;
}

function buildDiagStandaloneChartsHtml(r, ch) {
  const s2c = ch && ch.sys2_chart;
  return `
    <div class="charts-2x2">
      <div class="pane-box" id="pQ1"><div class="pane-hd"><div class="pane-t" style="color:#ffe082;">二图 · 日线趋势与信号：${esc(r.c1_cmd || "-")}</div><span class="pane-z" data-html2canvas-ignore="true">🔍放大</span></div><div id="chQ1" class="c-k"></div><div class="pane-bot">黄线生命线 · 虚线六十日线 · 纯汉字信号标注</div></div>
      <div class="pane-box" id="pS2Chip"><div class="pane-hd"><div class="pane-t" style="color:#ff6b7a;">三图 · 六十日获利盘对比套牢压顶</div><span class="pane-z" data-html2canvas-ignore="true">🔍放大</span></div><div id="chS2Chip" class="c-k"></div><div class="pane-bot">最新获利盘 ${s2c && s2c.last_win_chip != null ? s2c.last_win_chip + "%" : "-"} ｜ 上方二至十二区间套牢压顶 ${s2c && s2c.last_ov_ratio != null ? s2c.last_ov_ratio + "%" : "-"}</div></div>
      <div class="pane-box" id="pS2Udv"><div class="pane-hd"><div class="pane-t" style="color:#7dd3fc;">四图 · 十日涨跌吸筹量比</div><span class="pane-z" data-html2canvas-ignore="true">🔍放大</span></div><div id="chS2Udv" class="c-sub"></div><div class="pane-bot">当前吸筹量比 ${s2c && s2c.last_udv10 != null ? s2c.last_udv10 + "倍" : "-"}（蓝柱≥一点二代表吸筹强于抛压）</div></div>
      <div class="pane-box" id="pQ3"><div class="pane-hd"><div class="pane-t" style="color:#ff6b7a;">五图 · 六灯排座矩阵：${esc(r.c3_top || "-")}</div><span class="pane-z" data-html2canvas-ignore="true">🔍放大</span></div><div id="chQ3" class="c-sub"></div><div class="pane-bot">${esc(r.c3_bot || "一大势 · 二多空 · 三量能 · 四承接 · 五动能 · 六拐点")}</div></div>
    </div>
  `;
}

let OPEN_IS_STANDALONE_DIAG = false;

async function openStockDetail(code, viewSys, opts = {}) {
  const c = String(code || "").trim();
  const r = (STATE.rows || []).find(x => String(x.code).trim() === c);
  if (!r) return;
  const dm = document.getElementById("detailModal");
  const keepScroll = Boolean(opts && opts.preserveScroll && dm && dm.classList.contains("show") && OPEN_CODE === c);
  const savedScrollTop = keepScroll ? dm.scrollTop : 0;

  const isStandaloneDiag = (Boolean(opts && opts.forceDiagMode) || isDiagStandaloneStock(r)) && !(opts && opts.forceStrategyView);
  OPEN_IS_STANDALONE_DIAG = isStandaloneDiag;

  MODAL_OPEN_SEQ++;
  const mySeq = MODAL_OPEN_SEQ;
  OPEN_CODE = c;
  OPEN_VIEW_SYS = viewSys || (r.sys2_active && !r.sys1_active ? "sys2" : "sys1");

  const card = (OPEN_VIEW_SYS === "sys2" ? r.sys2_card : r.sys1_card) || {};
  const lw3 = r.lw_3layer || {};
  const px = Number(r.price || 0);
  const chg = Number(r.change_pct || 0);
  const isH = isHolding(r);
  const posLine = (!isH && card.show_position) ? `<div style="margin-top:6px;font-size:12px;color:#34f59f;font-weight:800;">💰 建议仓位：${esc(calcSharesLine(r, OPEN_VIEW_SYS))}</div>` : "";
  const lwStale = lw3.has_lw && isTsStaleMinutes(r.lw_ts, 60);
  const lwPillHtml = lw3.has_lw
    ? `<span class="ds-fpill ${lwStale ? 'warn' : 'ok'}">⚡ 老王 ${esc(fmtShortTs(r.lw_ts) || "已验")}${lwStale ? "·超60分待复验" : "·鲜活"}</span>`
    : `<span class="ds-fpill warn">⏳ 尚未验老王</span>`;
  const chNow = CHARTS_MAP[c];
  const isCloudChart = Boolean(chNow && !chNow.is_local_only && Array.isArray(chNow.l_rows) && chNow.l_rows.length === 6);
  const chartSrcPill = isCloudChart
    ? `<span class="ds-fpill ok">☁️ 云端双系统精标</span>`
    : `<span class="ds-fpill ok">⚡ 本地0.5秒独立双系统算图</span>`;

  const effRuler = getEffectiveRulerForStock(r, OPEN_VIEW_SYS, isStandaloneDiag);

  const sheet = document.getElementById("detailSheet");
  sheet.className = isStandaloneDiag ? "detail-sheet is-diag-mode" : "detail-sheet";

  sheet.innerHTML = `
    <div class="ds-head">
      <div style="min-width:0;flex:1;">
        <div class="ds-title">${esc(r.name)} (${esc(c)}) <span id="modalLivePx" class="${chg >= 0 ? 'up' : 'down'}" style="margin-left:6px;">${px.toFixed(2)} (${chg >= 0 ? '+' : ''}${chg.toFixed(2)}%)</span></div>
        <div class="ds-sub">${esc(r.real_industry || "沪深主板")} ｜ 流通 ${r.mv ? Math.round(r.mv) + '亿' : '-'} ｜ 换手 ${r.hsl != null ? Number(r.hsl).toFixed(1) + '%' : '-'}${r.dual_resonance ? ' ｜ 🔥双系统同时看中' : ''}</div>
        <div class="ds-fresh-bar">
          <span class="ds-fpill ok">🕒 现价 ${esc(LAST_LIVE_STR)}</span>
          ${lwPillHtml}
          ${chartSrcPill}
        </div>
      </div>
      <button class="ds-close" onclick="closeDetailModal()">关闭 ✕</button>
    </div>

    ${buildDetailNavBarHtml(c)}

    <div class="view-switch">
      <button class="vs-btn ${OPEN_VIEW_SYS === 'sys1' ? 'active s1' : ''}" onclick="openStockDetail('${esc(c)}','sys1',{preserveScroll:true})">🏆 用四核波段看${r.sys1_active ? '（已命中）' : '（体检）'}</button>
      <button class="vs-btn ${OPEN_VIEW_SYS === 'sys2' ? 'active s2' : ''}" onclick="openStockDetail('${esc(c)}','sys2',{preserveScroll:true})">🔷 用首板与起爆看${r.sys2_active ? '（已命中）' : '（体检）'}</button>
    </div>

    <div class="ds-act-bar" data-html2canvas-ignore="true">
      <button class="ds-btn lw" onclick="goFetchLaowang(['${esc(c)}'],'${esc(c)}')">⚡ 一键更新老王</button>
      <button class="ds-btn hold" onclick="openHoldModal('${esc(c)}','${OPEN_VIEW_SYS}')">${isH ? '💼 卖出/持仓' : '+ 记入持仓'}</button>
      <button class="ds-btn" onclick="fastRefreshCurrentStock()">🔄 原地秒刷</button>
      <button class="ds-btn shot" id="btnDetailShot" onclick="captureDetailScreenshot()">📸 截长图</button>
      <button class="ds-btn del" onclick="openSingleDelete('${esc(c)}','${esc(r.name)}')">🗑️ 移出</button>
    </div>

    <div id="detailDecisionSlot">${buildPlainDecisionCardHtml(r, OPEN_VIEW_SYS, isStandaloneDiag, effRuler)}</div>
    <div id="detailRulerSlot">${buildPriceRulerHtml(effRuler, px, r)}</div>
    <div id="detailBriefSlot">${buildPlainBriefFoldHtml(r, OPEN_VIEW_SYS, isStandaloneDiag, posLine)}</div>

    <div class="layer-sec-lbl"><span>一、主走势图（三周期秒切 · 轻点放大）</span><span>分时 · 十日曲线 · 日线</span></div>
    <div class="intraday-box" id="fsPaneBox">
      <div class="top-ch-tabs" onclick="event.stopPropagation()">
        <button type="button" class="tch-tab ${OPEN_TOP_TAB === 'fs' ? 'active' : ''}" id="tchTab_fs" onclick="renderTopChartTab('fs', true)">⚡ 分时</button>
        <button type="button" class="tch-tab ${OPEN_TOP_TAB === 'd10' ? 'active' : ''}" id="tchTab_d10" onclick="renderTopChartTab('d10', false)">🌊 十日曲线</button>
        <button type="button" class="tch-tab ${OPEN_TOP_TAB === 'dk' ? 'active' : ''}" id="tchTab_dk" onclick="renderTopChartTab('dk', false)">🕯️ 日线</button>
      </div>
      <div class="pane-hd">
        <div class="pane-t" style="color:#ffe082;" id="fsTitle">⚡ 实时分时（加载中...）</div>
        <span class="pane-z" data-html2canvas-ignore="true">🔍 点图放大</span>
      </div>
      <div id="chFs" class="c-intraday"></div>
    </div>

    <div id="detailChipSlot">${r.deep_audit ? buildDeepAuditSectionHtml(r.deep_audit, r) : buildPendingCalcCardHtml(c, r.name)}</div>

    <div class="layer-sec-lbl"><span>三、${isStandaloneDiag ? '🩺 一键诊股综合体检四图（趋势·获利盘压顶·吸筹量比·六灯）' : (OPEN_VIEW_SYS === 'sys2' ? '🔷 首板与起爆专属四联图（独立指标）' : '🏆 四核波段专属四联图（纯汉字标注＋共振雷达＋资金流＋六灯）')}</span><span>轻点放大</span></div>
    <div id="quadChartsBox" style="color:#cbd5e1;text-align:center;padding:18px;font-size:12px;">⏳ 正在极速加载专属四联图...</div>
    <div class="shot-wm">双系统实战驾驶舱 · ${isStandaloneDiag ? '🩺一键诊股独立评价页' : (OPEN_VIEW_SYS === 'sys2' ? '🔷首板与起爆视角' : '🏆四核波段视角')} · 截屏时间 ${esc(getBjNow().full)}</div>
  `;

  dm.classList.add("show");
  if (keepScroll) dm.scrollTop = savedScrollTop;
  else dm.scrollTop = 0;

  disposeAllCharts();
  renderTopChartTab(OPEN_TOP_TAB || "fs", Boolean(opts && opts.forceTopFetch) || OPEN_TOP_TAB === "fs");

  if (!CHARTS_MAP[c] && !r.need_calc) {
    await ensureChartsLoaded(false);
    if (mySeq !== MODAL_OPEN_SEQ || OPEN_CODE !== c) return;
  }

  if ((!CHARTS_MAP[c] || !r.deep_audit || !Array.isArray(CHARTS_MAP[c].l_rows) || CHARTS_MAP[c].l_rows.length !== 6) && typeof echarts !== "undefined") {
    const localOk = await hydrateStockLocalFast(c, false);
    if (mySeq !== MODAL_OPEN_SEQ || OPEN_CODE !== c) return;
    if (localOk) {
      const effRulerNew = getEffectiveRulerForStock(r, OPEN_VIEW_SYS, isStandaloneDiag);
      const decEl = document.getElementById("detailDecisionSlot");
      if (decEl) decEl.innerHTML = buildPlainDecisionCardHtml(r, OPEN_VIEW_SYS, isStandaloneDiag, effRulerNew);
      const ruEl = document.getElementById("detailRulerSlot");
      if (ruEl) ruEl.innerHTML = buildPriceRulerHtml(effRulerNew, Number(r.price || 0), r);
      const brEl = document.getElementById("detailBriefSlot");
      if (brEl) brEl.innerHTML = buildPlainBriefFoldHtml(r, OPEN_VIEW_SYS, isStandaloneDiag, posLine);
      const cpEl = document.getElementById("detailChipSlot");
      if (cpEl && r.deep_audit) cpEl.innerHTML = buildDeepAuditSectionHtml(r.deep_audit, r);
      if (!isModalOrInputBusy()) renderTable();
    }
  }

  const box = document.getElementById("quadChartsBox");
  const ch = CHARTS_MAP[c];
  if (ch && ch.chip_profile && typeof echarts !== "undefined") {
    const cDom = document.getElementById("chChip");
    if (cDom) {
      if (CHIP_INST) { try { CHIP_INST.dispose(); } catch (_) {} }
      CHIP_INST = echarts.init(cDom);
      CHIP_INST.setOption(buildChipProfileOption(ch.chip_profile, false));
      const cPane = document.getElementById("chipPaneBox");
      if (cPane) cPane.onclick = () => openZoomChart("chip", "300日筹码峰分布图", `主峰 ${Number(ch.chip_profile.main_peak_px || 0).toFixed(2)} · 近压套牢 ${ch.chip_profile.ov_2_12_pct ?? "-"}% · 脚下承接 ${ch.chip_profile.sup_0_10_pct ?? "-"}%`, "红柱=脚下获利筹码 / 灰蓝柱=头顶套牢筹码 / 黄线=现价 / 蓝虚线=主力主峰 / 红点线=第一强压");
    }
  }
  if (!ch || typeof echarts === "undefined") {
    box.innerHTML = `<div class="pane-box" style="padding:14px;text-align:center;color:#cbd5e1;">暂未拉取到行情数据，请点上方「🔄 原地秒刷」重试。</div>`;
    if (keepScroll) dm.scrollTop = savedScrollTop;
    return;
  }

  if (isStandaloneDiag && ch.sys2_chart) {
    box.innerHTML = buildDiagStandaloneChartsHtml(r, ch);
    const i1 = echarts.init(document.getElementById("chQ1")); i1.setOption(buildQuadChartOpt("c1", ch, false));
    const i2 = echarts.init(document.getElementById("chS2Chip")); i2.setOption(buildSys2ChartOpt("s2_chip", ch.sys2_chart, false));
    const i3 = echarts.init(document.getElementById("chS2Udv")); i3.setOption(buildSys2ChartOpt("s2_udv", ch.sys2_chart, false));
    const i4 = echarts.init(document.getElementById("chQ3")); i4.setOption(buildQuadChartOpt("c3", ch, false));
    ACTIVE_CHARTS = [i1, i2, i3, i4];
    document.getElementById("pQ1").onclick = () => openZoomChart("c1", "日线趋势与纯汉字信号", r.c1_cmd, "黄线生命线 · 虚线六十日线");
    document.getElementById("pS2Chip").onclick = () => openZoomChart("s2_chip", "六十日获利盘对比套牢压顶", "红线获利盘 · 绿线套牢压顶", "压顶越低越容易拉升");
    document.getElementById("pS2Udv").onclick = () => openZoomChart("s2_udv", "十日涨跌吸筹量比", "上涨日均量 ÷ 下跌日均量", "≥1.20 代表吸筹强于抛压");
    document.getElementById("pQ3").onclick = () => openZoomChart("c3", "六灯排座体检矩阵", r.c3_top, r.c3_bot);
  } else if (OPEN_VIEW_SYS === "sys2") {
    const s2c = ch.sys2_chart;
    if (!s2c) {
      box.innerHTML = `<div class="pane-box" style="padding:18px;text-align:center;color:#cbd5e1;">该股尚未生成首板起爆专属四图，请点上方「🔄 原地秒刷」。</div>`;
      if (keepScroll) dm.scrollTop = savedScrollTop;
      return;
    }
    box.innerHTML = `
      <div class="charts-2x2">
        <div class="pane-box" id="pS2K"><div class="pane-hd"><div class="pane-t" style="color:#ffe082;">二图 · 日线与警戒止损十日线（${esc(s2c.cond_cn || "首板起爆")}）</div><span class="pane-z" data-html2canvas-ignore="true">🔍放大</span></div><div id="chS2K" class="c-k"></div><div class="pane-bot">绿线警戒 ${Number(s2c.buy_line || 0).toFixed(2)} ｜ 红线硬损 ${Number(s2c.stop_line || 0).toFixed(2)} ｜ 黄线十日均线</div></div>
        <div class="pane-box" id="pS2Chip"><div class="pane-hd"><div class="pane-t" style="color:#ff6b7a;">三图 · 六十日获利盘对比套牢压顶</div><span class="pane-z" data-html2canvas-ignore="true">🔍放大</span></div><div id="chS2Chip" class="c-k"></div><div class="pane-bot">最新获利盘 ${s2c.last_win_chip ?? "-"}% ｜ 上方2~12%套牢压顶 ${s2c.last_ov_ratio ?? "-"}%（黄线=15%低套牢门槛）</div></div>
        <div class="pane-box" id="pS2Udv"><div class="pane-hd"><div class="pane-t" style="color:#7dd3fc;">四图 · 十日涨跌吸筹量比</div><span class="pane-z" data-html2canvas-ignore="true">🔍放大</span></div><div id="chS2Udv" class="c-sub"></div><div class="pane-bot">当前吸筹量比 ${s2c.last_udv10 ?? "-"}倍（蓝柱≥1.20代表买盘明显强于抛盘）</div></div>
        <div class="pane-box" id="pS2Vol"><div class="pane-hd"><div class="pane-t" style="color:#e2e8f0;">五图 · 日成交量与五日二十日均量</div><span class="pane-z" data-html2canvas-ignore="true">🔍放大</span></div><div id="chS2Vol" class="c-sub"></div><div class="pane-bot">红柱收阳 ｜ 绿柱收阴 ｜ 黄线五日均量 · 紫线二十日均量</div></div>
      </div>
    `;
    const i1 = echarts.init(document.getElementById("chS2K")); i1.setOption(buildSys2ChartOpt("s2_k", s2c, false));
    const i2 = echarts.init(document.getElementById("chS2Chip")); i2.setOption(buildSys2ChartOpt("s2_chip", s2c, false));
    const i3 = echarts.init(document.getElementById("chS2Udv")); i3.setOption(buildSys2ChartOpt("s2_udv", s2c, false));
    const i4 = echarts.init(document.getElementById("chS2Vol")); i4.setOption(buildSys2ChartOpt("s2_vol", s2c, false));
    ACTIVE_CHARTS = [i1, i2, i3, i4];
    document.getElementById("pS2K").onclick = () => openZoomChart("s2_k", "首板与起爆日K主图", s2c.cond_cn, "黄线十日均线 · 绿虚线警戒买位 · 红虚线硬止损");
    document.getElementById("pS2Chip").onclick = () => openZoomChart("s2_chip", "近60日获利盘 vs 套牢压顶", "红线=获利盘(%) / 绿线=上方套牢压顶(%)", "压顶越低、获利盘越稳，拉升阻力越小");
    document.getElementById("pS2Udv").onclick = () => openZoomChart("s2_udv", "近10日吸筹量比", "上涨日均量 ÷ 下跌日均量", "≥1.20 代表近期阳线放量吸筹、阴线缩量洗盘");
    document.getElementById("pS2Vol").onclick = () => openZoomChart("s2_vol", "成交量与均量", "万手", "黄线=5日均量 / 紫线=20日均量");
  } else {
    const optCloudTip = ch.is_local_only
      ? `<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;background:var(--detail-card);border:1px dashed var(--border);border-radius:9px;padding:6px 10px;margin-bottom:8px;font-size:11px;color:#cbd5e1;" data-html2canvas-ignore="true"><span>⚡ 以上四核4联图与六灯均已手机本地 <b>0.5 秒实时算出</b>（免等云端）。如需后台同步通达信云端精标可按需点击：</span><button type="button" class="pill-btn" id="btnCloudCalcOne" onclick="triggerSingleStockCloudCalc('${esc(c)}')">☁️ 后台补云端精标</button></div>`
      : "";
    box.innerHTML = `
      ${optCloudTip}
      <div class="charts-2x2">
        <div class="pane-box" id="pQ1"><div class="pane-hd"><div class="pane-t" style="color:#ffe082;">二图 · 日线主图：${esc(r.c1_cmd || "-")}</div><span class="pane-z" data-html2canvas-ignore="true">🔍放大</span></div><div id="chQ1" class="c-k"></div><div class="pane-bot">完整汉字标志：启 / 底 / 突 / 攻 / 推 / 吸 / 落 / 破</div></div>
        <div class="pane-box" id="pQ4"><div class="pane-hd"><div class="pane-t" style="color:#ffe082;">三图 · 共振排雷雷达</div><span class="pane-z" data-html2canvas-ignore="true">🔍放大</span></div><div id="chQ4" class="c-k"></div><div class="pane-bot">${esc(r.c4_top || "龙/突/攻/推/吸/底启 · 破/炸/雷/落/阴/压/撤")}</div></div>
        <div class="pane-box" id="pQ2"><div class="pane-hd"><div class="pane-t" style="color:#ff6b7a;">四图 · 日线估算资金：${esc(r.c2_top || "-")}</div><span class="pane-z" data-html2canvas-ignore="true">🔍放大</span></div><div id="chQ2" class="c-sub"></div><div class="pane-bot">${esc(r.c2_bot || "-")}</div></div>
        <div class="pane-box" id="pQ3"><div class="pane-hd"><div class="pane-t" style="color:#ff6b7a;">五图 · 六灯排座矩阵：${esc(r.c3_top || "-")}</div><span class="pane-z" data-html2canvas-ignore="true">🔍放大</span></div><div id="chQ3" class="c-sub"></div><div class="pane-bot">${esc(r.c3_bot || "-")}</div></div>
      </div>
    `;
    const i1 = echarts.init(document.getElementById("chQ1")); i1.setOption(buildQuadChartOpt("c1", ch, false));
    const i4 = echarts.init(document.getElementById("chQ4")); i4.setOption(buildQuadChartOpt("c4", ch, false));
    const i2 = echarts.init(document.getElementById("chQ2")); i2.setOption(buildQuadChartOpt("c2", ch, false));
    const i3 = echarts.init(document.getElementById("chQ3")); i3.setOption(buildQuadChartOpt("c3", ch, false));
    ACTIVE_CHARTS = [i1, i4, i2, i3];
    document.getElementById("pQ1").onclick = () => openZoomChart("c1", "四核波段日K主图", r.c1_cmd, "黄线生命线 · 虚线六十日线 · 纯汉字信号标注");
    document.getElementById("pQ4").onclick = () => openZoomChart("c4", "右侧共振与排雷雷达", r.c4_top, r.c4_bot);
    document.getElementById("pQ2").onclick = () => openZoomChart("c2", "日线估算资金流", r.c2_top, r.c2_bot);
    document.getElementById("pQ3").onclick = () => openZoomChart("c3", "六灯排座体检矩阵", r.c3_top, r.c3_bot);
  }
  if (keepScroll) dm.scrollTop = savedScrollTop;
}

function openHoldModal(code, fromSys) {
  const c = String(code || "").trim();
  const r = (STATE.rows || []).find(x => String(x.code).trim() === c);
  if (!r) return;
  EDIT_HOLD_CODE = c;
  document.getElementById("holdModalTitle").textContent = `💼 持仓/卖出：${r.name}(${c})`;
  let defTrack = "sys1_quad";
  if (r.hold_strategy_id === "sys2_v193" || fromSys === "sys2") {
    const cid = (r.exit_profile && r.exit_profile.cond_id) || (r.sys2_card && r.sys2_card.cond_id) || "";
    defTrack = (cid === "COND_F01_VCP") ? "sys2_f01" : "sys2_f05";
  }
  document.getElementById("holdTrackSelect").value = defTrack;
  document.getElementById("holdCostInput").value = Number(r.hold_cost || 0) > 0 ? r.hold_cost : (Number(r.price || 0) > 0 ? Number(r.price).toFixed(2) : "");
  document.getElementById("holdHalfInput").value = Number(r.hold_half_sell_px || 0) > 0 ? r.hold_half_sell_px : "";
  document.getElementById("holdPeakInput").value = Number(r.hold_peak || 0) > 0 ? r.hold_peak : "";
  document.getElementById("holdSellPxInput").value = Number(r.price || 0) > 0 ? Number(r.price).toFixed(2) : "";
  document.getElementById("holdSellNoteInput").value = "";
  updateSellPreview();
  openModal("holdModal");
}

function updateSellPreview() {
  const el = document.getElementById("sellPrevTxt");
  if (!el) return;
  const b = parseFloat(document.getElementById("holdCostInput").value);
  const s = parseFloat(document.getElementById("holdSellPxInput").value);
  if (!(b > 0) || !(s > 0)) { el.innerHTML = "填入买入价与卖出价后自动试算净盈亏（扣0.20%费用）"; return; }
  const net = ((s - b) / b * 100.0) - 0.20;
  el.innerHTML = `预计扣费实盘净盈亏：<b class="${net >= 0 ? 'up' : 'down'}">${net >= 0 ? '+' : ''}${net.toFixed(2)}%</b>`;
}

function _buildExitProfileByTrack(trackVal) {
  if (trackVal === "sys2_f05") {
    return { strategy_id: "sys2_v193", cond_id: "COND_F05_LOCK", rule_id: "sys2_f05_t2fast", rule_cn: "锁筹首板·2天快周转(+4.5%锁+3%垫/硬损-5.2%)" };
  }
  if (trackVal === "sys2_f01") {
    return { strategy_id: "sys2_v193", cond_id: "COND_F01_VCP", rule_id: "sys2_f01_ma10_t20", rule_cn: "底部起爆·轻仓波段(硬损-6.5%/破10日均线/20天)" };
  }
  return { strategy_id: "sys1_quad", rule_id: "sys1_s7_t1cut_t5", rule_cn: "四核波段·卖7卖半+次日破位速砍(5天)" };
}

async function saveHolding() {
  if (!EDIT_HOLD_CODE) return closeModal("holdModal");
  const c = EDIT_HOLD_CODE;
  const cost = parseFloat(document.getElementById("holdCostInput").value);
  if (!(cost > 0)) return alert("请输入大于 0 的买入成本价");
  const half = parseFloat(document.getElementById("holdHalfInput").value) || 0;
  const rawPeak = parseFloat(document.getElementById("holdPeakInput").value) || 0;
  const trackVal = document.getElementById("holdTrackSelect").value;
  const ep = _buildExitProfileByTrack(trackVal);
  const r = (STATE.rows || []).find(x => String(x.code).trim() === c);
  const name = r ? r.name : c;
  const peak = Math.round(Math.max(cost, rawPeak, Number((r && r.price) || 0)) * 1000) / 1000;
  const today = String(STATE.trade_date || getBjNow().date);

  clearSoldTombstone(c);
  const hMap = getLocalHoldMap();
  hMap[c] = { cost, peak, half: half > 0 ? half : null, date: (r && r.hold_date) || today, strategy_id: ep.strategy_id, exit_profile: ep };
  saveLocalHoldMap(hMap);
  if (r) {
    r.hold_cost = cost; r.hold_peak = peak; r.hold_half_sell_px = half > 0 ? half : null;
    r.hold_date = r.hold_date || today; r.hold_strategy_id = ep.strategy_id; r.exit_profile = ep;
  }
  closeModal("holdModal");
  renderAll();
  if (OPEN_CODE === c) openStockDetail(c, OPEN_VIEW_SYS, { preserveScroll: true });

  if (!getPat()) return showToast(`✅ ${name} 持仓已存本机（绑定遥控钥匙后可同步云端闹钟）`, "warn", 4000);
  showToast(`⏳ 正在将 ${name} 持仓写入独立保险箱...`, "busy");
  try {
    await ghUpdateJson("holdings.json", obj => {
      const mp = (obj && typeof obj === "object" && !Array.isArray(obj)) ? Object.assign({}, obj) : {};
      mp[c] = { code: c, name, hold_cost: cost, hold_peak: peak, hold_half_sell_px: half > 0 ? half : null, hold_date: (r && r.hold_date) || today, strategy_id: ep.strategy_id, exit_profile: ep, updated_at: getBjNow().full };
      return mp;
    }, `持仓保险箱记录 ${c}`, {});
    await ghUpdateJson("stock_pool.json", pool => {
      const list = Array.isArray(pool) ? pool : [];
      const hit = list.find(x => String(x.code).trim() === c);
      if (hit) { hit.hold_cost = cost; hit.hold_peak = peak; hit.hold_half_sell_px = half > 0 ? half : undefined; hit.hold_date = hit.hold_date || today; hit.hold_strategy_id = ep.strategy_id; hit.exit_profile = ep; }
      else list.unshift({ code: c, name, group: "手动自选", source: "manual", added_date: today, hold_cost: cost, hold_peak: peak, hold_date: today, hold_strategy_id: ep.strategy_id, exit_profile: ep });
      return list;
    }, `同步持仓 ${c}`, []);
    await persistStateToGitHub();
    showToast(`✅ ${name}(${c}) 已锁定「${ep.rule_cn.split('·')[0]}」并同步云端！`, "done", 4200);
  } catch (e) { showToast(`⚠️ 持仓已存本机，云端同步失败：${esc(e.message)}`, "err", 5000); }
}

async function confirmSellAndRemove() {
  if (!EDIT_HOLD_CODE) return closeModal("holdModal");
  const c = EDIT_HOLD_CODE;
  const r = (STATE.rows || []).find(x => String(x.code).trim() === c);
  const buyP = parseFloat(document.getElementById("holdCostInput").value) || (r ? Number(r.hold_cost || 0) : 0);
  const sellP = parseFloat(document.getElementById("holdSellPxInput").value);
  const note = String(document.getElementById("holdSellNoteInput").value || "").trim();
  if (!(buyP > 0) || !(sellP > 0)) return alert("请填写有效的买入价与卖出价");

  const name = r ? r.name : c;
  const sellDate = String(STATE.trade_date || getBjNow().date);
  const buyDate = (r && r.hold_date) || sellDate;
  const gross = Math.round(((sellP - buyP) / buyP * 100.0) * 100) / 100;
  const net = Math.round((gross - 0.20) * 100) / 100;
  const rec = {
    id: `TRD_${Date.now()}_${c}`, code: c, name,
    buy_date: buyDate, buy_price: buyP, sell_date: sellDate, sell_price: sellP,
    gross_pct: gross, net_pct: net, note: note || (net >= 0 ? "实盘止盈平仓" : "实盘止损平仓"),
    closed_at: getBjNow().full,
  };

  markSoldTombstone(c);
  const hMap = getLocalHoldMap(); delete hMap[c]; saveLocalHoldMap(hMap);
  const lwMap = getLocalLwMap(); delete lwMap[c]; saveLocalLwMap(lwMap);
  SELECTED_CODES.delete(c);
  STATE.rows = (STATE.rows || []).filter(x => String(x.code).trim() !== c);
  closeModal("holdModal");
  if (OPEN_CODE === c) closeDetailModal();
  renderAll();

  if (!getPat()) return showToast(`✅ ${name} 已卖出移出本机列表（净${net >= 0 ? '+' : ''}${net.toFixed(2)}%），绑定钥匙后可同步云端账本`, "warn", 5000);
  showToast(`⏳ 正在写入实盘交割单并将 ${name}(${c}) 从关注池彻底移出...`, "busy");
  try {
    await ghUpdateJson("trade_ledger.json", arr => { const l = Array.isArray(arr) ? arr : []; l.unshift(rec); return l; }, `实盘卖出记账 ${name}(${c}) ${net >= 0 ? '+' : ''}${net.toFixed(2)}%`, []);
    await ghUpdateJson("holdings.json", obj => { const mp = (obj && typeof obj === "object" && !Array.isArray(obj)) ? Object.assign({}, obj) : {}; delete mp[c]; return mp; }, `卖出移出持仓保险箱 ${c}`, {});
    await ghUpdateJson("stock_pool.json", pool => (Array.isArray(pool) ? pool.filter(x => String(x.code).trim() !== c) : []), `卖出平仓同步移出关注池 ${c}`, []);
    await persistStateToGitHub();
    showToast(`✅ ${name} 卖出成功（净盈亏 <b>${net >= 0 ? '+' : ''}${net.toFixed(2)}%</b>），已记账并从关注池彻底移出，刷新永不再出现！`, "done", 6000);
  } catch (e) { showToast(`⚠️ 本机已移出，云端同步异常：${esc(e.message)}`, "err", 5500); }
}

async function clearHoldingMistake() {
  if (!EDIT_HOLD_CODE) return closeModal("holdModal");
  const c = EDIT_HOLD_CODE;
  const r = (STATE.rows || []).find(x => String(x.code).trim() === c);
  const hMap = getLocalHoldMap(); hMap[c] = { cleared: true }; saveLocalHoldMap(hMap);
  if (r) { r.hold_cost = null; r.hold_peak = null; r.hold_half_sell_px = null; r.hold_date = null; }
  closeModal("holdModal");
  renderAll();
  if (getPat()) {
    try {
      await ghUpdateJson("holdings.json", obj => { const mp = (obj && typeof obj === "object" && !Array.isArray(obj)) ? Object.assign({}, obj) : {}; delete mp[c]; return mp; }, `清除误录持仓 ${c}`, {});
      await ghUpdateJson("stock_pool.json", pool => (Array.isArray(pool) ? pool.map(x => { if (String(x.code).trim() === c) { delete x.hold_cost; delete x.hold_peak; delete x.hold_date; delete x.hold_half_sell_px; } return x; }) : []), `清除误录 ${c}`, []);
      await persistStateToGitHub();
    } catch (_) {}
  }
  showToast(`✅ 已清除 ${c} 持仓误录，股票保留在自选池中。`, "done", 3200);
}



function openCapitalModal() {
  DRAFT_RISK_MODE = RISK_MODE;
  document.getElementById("capInput").value = USER_CAPITAL;
  renderModeCardsLive();
  openModal("capModal");
}
function setCapQuick(v) {
  document.getElementById("capInput").value = v;
  renderModeCardsLive();
}
function selectRiskModeCard(modeKey) {
  DRAFT_RISK_MODE = modeKey;
  renderModeCardsLive();
}
function renderModeCardsLive() {
  const wrap = document.getElementById("modeCardsWrap");
  if (!wrap) return;
  const cap = Math.max(5000, parseFloat(document.getElementById("capInput").value) || USER_CAPITAL);
  const cards = [
    {
      key: "conservative", title: "🛡️ 稳健3仓 · 卖7速砍", tag: "默认推荐 · 低回撤",
      money: `按 ${fmtWanMoney(cap)} 本金：最多拿3只 ｜ 👑皇冠买 ${fmtWanMoney(cap * 0.50)}(50%) ｜ 🔥火焰/🚀火箭买 ${fmtWanMoney(cap * 0.35)}(35%) ｜ 💧水滴买 ${fmtWanMoney(cap * 0.20)}(20%)`,
      desc: "怎么操作：买后死守 -4.5% 硬止损；若买入次日尾盘跌超 -2% 且压在均价线下 14:50 直接速砍换现金；涨到 +3% 先卖一半落袋，余半守成本保本冲 +7% 或满 5 天清仓（6年回撤压在 -4.8%）。",
    },
    {
      key: "balanced_pair", title: "🎯 稳健3仓 · 分引擎配卖", tag: "强突吃主升",
      money: `按 ${fmtWanMoney(cap)} 本金：最多拿3只 ｜ 👑皇冠 ${fmtWanMoney(cap * 0.50)} ｜ 🔥火焰/🚀火箭 ${fmtWanMoney(cap * 0.35)} ｜ 💧水滴 ${fmtWanMoney(cap * 0.20)}`,
      desc: "怎么操作：👑皇冠/🔥火焰走「卖7速砍」稳健落袋；🚀火箭放量强突/💧水滴走「卖10锁利」（涨 +2.5% 抬保本、冲 +6% 锁死 +5% 利润垫防卖飞），适合博强突连涨。",
    },
    {
      key: "aggressive", title: "🚀 激进2仓 · 集中火力", tag: "高弹性 · 重拳出击",
      money: `按 ${fmtWanMoney(cap)} 本金：最多集中拿2只 ｜ 👑皇冠买 ${fmtWanMoney(cap * 0.60)}(60%) ｜ 🔥火焰/🚀火箭买 ${fmtWanMoney(cap * 0.45)}(45%) ｜ 💧水滴买 ${fmtWanMoney(cap * 0.30)}(30%)`,
      desc: "怎么操作：单票仓位更集中，卖出纪律同「卖7速砍」（-4.5%硬损 / 次日-2%压均价速砍 / +3%卖半 / +7%全清），收益弹性更大但单票波动更高（6年最大回撤约 -7.1%）。",
    },
  ];
  wrap.innerHTML = cards.map(it => `
    <div class="mode-card ${DRAFT_RISK_MODE === it.key ? 'active' : ''}" onclick="selectRiskModeCard('${it.key}')">
      <div class="mc-hd">
        <span class="mc-title">${esc(it.title)}</span>
        <span class="mc-tag">${DRAFT_RISK_MODE === it.key ? '✓ 当前选中' : esc(it.tag)}</span>
      </div>
      <div class="mc-money">${esc(it.money)}</div>
      <div class="mc-desc">${esc(it.desc)}</div>
    </div>
  `).join("");
}
function saveCapitalModal() {
  const v = parseFloat(document.getElementById("capInput").value);
  if (!(v >= 5000)) return showToast("⚠️ 请输入不少于 5000 元的本金", "warn", 3000);
  USER_CAPITAL = Math.round(v);
  RISK_MODE = DRAFT_RISK_MODE || "conservative";
  localStorage.setItem(KEY_CAP, String(USER_CAPITAL));
  localStorage.setItem(KEY_RISK, RISK_MODE);
  closeModal("capModal");
  renderAll();
  if (OPEN_CODE) openStockDetail(OPEN_CODE, OPEN_VIEW_SYS, { preserveScroll: true });
  showToast(`✅ 已切换为「${esc(getRiskModeLabel(RISK_MODE))}」· 本金 ${fmtRmb(USER_CAPITAL)}，全盘建议股数已同步更新！`, "done", 3400);
}
function cycleRiskMode() { openCapitalModal(); }


function startCloudRunTracker(label = "云端任务") {
  if (!getPat() || !REPO) return;
  hideCloudTracker();
  const startedAt = Date.now();
  showCloudTracker(`☁️ ${label}已提交，正在排队…`, "");
  let seenRunning = false;
  let polls = 0;

  CLOUD_TRACK_TIMER = setInterval(async () => {
    polls++;
    const sec = Math.round((Date.now() - startedAt) / 1000);
    if (polls > 40) {
      hideCloudTracker();
      showToast(`⚠️ ${label}耗时较长，可稍后点底栏「🔄 同步刷新」查看结果`, "warn", 4500);
      return;
    }
    try {
      const res = await ghReq("actions/runs?per_page=3");
      const runs = (res && Array.isArray(res.workflow_runs)) ? res.workflow_runs : [];
      const hit = runs.find(w => {
        const nm = String(w.name || "");
        const cr = Date.parse(w.created_at || "");
        return !nm.includes("APK") && !nm.includes("安卓") && (!isNaN(cr) && cr >= startedAt - 25000);
      });
      if (!hit) {
        showCloudTracker(`☁️ ${label}等待云端接单（${sec}秒）…`, "");
        return;
      }
      if (hit.status === "queued" || hit.status === "waiting") {
        showCloudTracker(`☁️ ${label}排队中（${sec}秒）…`, "");
      } else if (hit.status === "in_progress") {
        seenRunning = true;
        showCloudTracker(`⚙️ ${label}计算中（已用 ${sec}秒）…`, "");
      } else if (hit.status === "completed") {
        hideCloudTracker();
        if (hit.conclusion === "success") {
          showCloudTracker(`✅ ${label}已算完，正在拉取最新结果…`, "ok");
          await syncRefreshAll(true);
          setTimeout(hideCloudTracker, 2600);
          showToast(`✅ ${label}全部完成（共耗时 ${sec} 秒），页面已自动原地刷新至最新！`, "done", 5000);
        } else {
          showCloudTracker(`❌ ${label}运行异常(${hit.conclusion || "失败"})`, "fail");
          showToast(`❌ ${label}云端执行失败（${esc(hit.conclusion || "error")}），请到仓库 Actions 查看日志`, "err", 6500);
        }
      }
    } catch (_) {
      if (seenRunning) showCloudTracker(`⚙️ ${label}计算中（${sec}秒）…`, "");
    }
  }, 6000);
}

async function triggerCloudWatch(mode, extraInputs = {}) {
  if (!requirePat()) return;
  const label = mode === "screen_and_watch" ? "双系统同步选股" : (extraInputs.single_code ? `单票(${extraInputs.single_code})补算` : "云端重算");
  showToast(`🚀 正在远程启动「${label}」…`, "busy");
  try {
    const wfId = await resolveWorkflowId();
    await ghReq(`actions/workflows/${wfId}/dispatches`, "POST", { ref: "main", inputs: Object.assign({ run_mode: mode }, extraInputs) });
    showToast(`✅ 已成功启动「${label}」，顶部进度胶囊将实时追踪并在算完后自动刷新！`, "done", 4200);
    startCloudRunTracker(label);
  } catch (e) {
    showToast(`❌ 远程启动失败：${esc(e.message)}`, "err", 6500, () => triggerCloudWatch(mode, extraInputs));
  }
}

function openQuickUpdateModal() {
  const rows = STATE.rows || [];
  if (!rows.length) return showToast("⚠️ 当前股票池为空，请先选股或添加自选", "warn", 3000);
  const el = document.getElementById("quStatusDesc");
  if (el) {
    el.innerHTML = `当前全池 <b>${rows.length}</b> 只股票均已具备本地/云端完整双系统指标图；点下方第一个按钮 <b>3~5 秒</b>抓完老王明暗盘立刻重算分数与风控（绝不触发慢速云端等待）。`;
  }
  openModal("quickUpdateModal");
}

function runOneTapComboUpdate(forceChainCloud) {
  closeModal("quickUpdateModal");
  if (forceChainCloud) {
    try {
      localStorage.setItem(KEY_CHAIN_CLOUD, JSON.stringify({ mode: "watch_only", single_code: "", ts: Date.now() }));
    } catch (_) {}
  } else {
    localStorage.removeItem(KEY_CHAIN_CLOUD);
  }
  goFetchSmartLaowang();
}

function goFetchSmartLaowang() {
  const rows = STATE.rows || [];
  if (!rows.length) return showToast("⚠️ 当前全盘股票池为空，请先选股或添加自选", "warn", 3000);
  const ordered = rows.slice().sort((a, b) => {
    const ua = (a.lw_3layer && a.lw_3layer.has_lw) ? 1 : 0;
    const ub = (b.lw_3layer && b.lw_3layer.has_lw) ? 1 : 0;
    if (ua !== ub) return ua - ub;
    const pa = (isHolding(a) ? 3 : (a.sys1_active || a.sys2_active ? 2 : 1));
    const pb = (isHolding(b) ? 3 : (b.sys1_active || b.sys2_active ? 2 : 1));
    return pb - pa;
  });
  const codes = Array.from(new Set(ordered.map(r => String(r.code || "").trim()).filter(Boolean)));
  goFetchLaowang(codes, "");
}
function goFetchLaowang(customCodes, retCode = "") {
  const codes = Array.from(new Set(((Array.isArray(customCodes) && customCodes.length) ? customCodes : (STATE.rows || []).map(r => String(r.code || "").trim())).filter(Boolean)));
  if (!codes.length) return showToast("⚠️ 当前没有可查询的股票", "warn", 3000);
  showToast(`🚀 正在携带 <b>${codes.length}</b> 只股票前往老王验资（验完自动带回并重算分数）…`, "busy");
  try {
    localStorage.setItem(KEY_RETURN_CODE, JSON.stringify({ code: retCode || "", sys: OPEN_VIEW_SYS, room: ACTIVE_ROOM, diagMode: OPEN_IS_STANDALONE_DIAG, ts: Date.now() }));
  } catch (_) {}
  const backUrl = location.origin + location.pathname;
  const targetUrl = `https://stock.ossec.cn/tools#dwl_codes=${encodeURIComponent(codes.join(","))}&dwl_back=${encodeURIComponent(backUrl)}`;
  setTimeout(() => { location.href = targetUrl; }, 120);
}

function goFetchDiagLaowang() {
  const dRows = (STATE.rows || []).filter(isDiagStudioRow);
  if (!dRows.length) return showToast("ℹ️ 诊股工作台暂无股票，请先在上方输入框输入股票诊股", "warn", 3000);
  const codes = Array.from(new Set(dRows.map(r => String(r.code || "").trim()).filter(Boolean)));
  goFetchLaowang(codes, "");
}

function importLaowangLines(rawText, silent = false) {
  const byCode = {};
  (STATE.rows || []).forEach(r => { byCode[String(r.code).trim()] = r; });
  const lwMap = getLocalLwMap();
  const nowFull = getBjNow().full;
  let cnt = 0;
  String(rawText || "").split(/[\r\n;]+/).forEach(line => {
    const clean = line.trim(); if (!clean) return;
    const p = clean.split(/[\s,，\t]+/);
    const c = (p[0] || "").trim(), r = byCode[c];
    if (!r) return;
    const mp = (p[1] || "").trim(), ap = (p[2] || "").trim();
    if (mp && mp !== "ERR") r.lw_mingpan = mp;
    if (ap && ap !== "ERR") r.lw_anpan = ap;
    r.lw_ts = nowFull;
    lwMap[c] = { mp: r.lw_mingpan, ap: r.lw_anpan, ts: nowFull };
    appendLocalLwPt(c, parseWan(r.lw_mingpan), parseWan(r.lw_anpan), r.price, r.raw_amt_wan || r.amt_wan, nowFull);
    recalcRowAfterLaowangJs(r);
    cnt++;
  });
  if (cnt > 0) {
    STATE.lw_last_ts = nowFull;
    saveLocalLwMap(lwMap);
    renderAll();
    if (OPEN_CODE && byCode[OPEN_CODE]) {
      openStockDetail(OPEN_CODE, OPEN_VIEW_SYS, { preserveScroll: true, forceDiagMode: OPEN_IS_STANDALONE_DIAG });
    }
    if (!silent) {
      showToast(`⚡ 已瞬时更新 <b>${cnt}</b> 只股票老王明暗盘（${nowFull.slice(11, 16)}），分数与风控结论已到位！`, "done", 4200);
    }
    if (getPat() && REPO) {
      const td = String(STATE.trade_date || getBjNow().date);
      const updatedRows = Object.values(byCode).filter(x => x.lw_ts === nowFull);
      setTimeout(() => {
        ghUpdateJson("laowang_history.json", obj => {
          const root = (obj && typeof obj === "object" && obj.stocks) ? obj : { version: "V19.3", stocks: {} };
          updatedRows.forEach(ur => {
            const uc = String(ur.code).trim();
            const mpV = parseWan(ur.lw_mingpan), apV = parseWan(ur.lw_anpan);
            if (isNaN(mpV) && isNaN(apV)) return;
            const node = root.stocks[uc] || { daily: {}, intraday_date: "", intraday: [] };
            node.daily = node.daily || {};
            node.daily[td] = { date: td, dark_net: isNaN(apV) ? 0 : apV, bright_net: isNaN(mpV) ? 0 : mpV, amt: Number(ur.raw_amt_wan || ur.amt_wan || 0), price: Number(ur.price || 0), ts: nowFull };
            const dKeys = Object.keys(node.daily).sort();
            if (dKeys.length > 7) dKeys.slice(0, dKeys.length - 7).forEach(dk => delete node.daily[dk]);
            if (node.intraday_date !== td) { node.intraday_date = td; node.intraday = []; }
            node.intraday.push({ ts: nowFull, px: Number(ur.price || 0), vwap: Number(ur.live_vwap || ur.price || 0), amt: Number(ur.raw_amt_wan || ur.amt_wan || 0), mp: isNaN(mpV) ? 0 : mpV, ap: isNaN(apV) ? 0 : apV, hi: Number(ur.day_high || ur.price || 0), lo: Number(ur.day_low || ur.price || 0), zt: Boolean(ur.is_zt) });
            if (node.intraday.length > 260) node.intraday = node.intraday.slice(-260);
            root.stocks[uc] = node;
          });
          return root;
        }, `同步老王盘中轨迹(${cnt}只)`, { version: "V19.3", stocks: {} })
          .then(() => persistStateToGitHub())
          .catch(() => {});
      }, 80);
    }
  }
  return cnt;
}

function applyManualLaowang() {
  const raw = document.getElementById("importText").value.trim();
  if (!raw) return showToast("⚠️ 请先粘贴老王数据", "warn", 2600);
  if (importLaowangLines(raw) > 0) closeModal("importModal");
  else showToast("⚠️ 未匹配到清单中的股票代码", "warn", 3200);
}

function checkLaowangHashReturn() {
  const h = location.hash || "";
  if (!h.includes("dwl_lw=") && !h.includes("dwl_hub=")) return;
  const params = new URLSearchParams(h.replace(/^#/, ""));
  const lwRaw = params.get("dwl_lw") || "";
  try { history.replaceState(null, "", location.pathname + location.search); } catch (_) {}

  let ret = null;
  try {
    ret = JSON.parse(localStorage.getItem(KEY_RETURN_CODE) || "null");
    localStorage.removeItem(KEY_RETURN_CODE);
  } catch (_) {}
  if (ret && ret.room && (Date.now() - Number(ret.ts || 0)) < 15 * 60 * 1000) {
    ACTIVE_ROOM = ret.room;
  }

  if (lwRaw) importLaowangLines(lwRaw);

  if (ret && ret.code && (Date.now() - Number(ret.ts || 0)) < 15 * 60 * 1000) {
    openStockDetail(ret.code, ret.sys || "sys1", { preserveScroll: true, forceDiagMode: Boolean(ret.diagMode) });
  }

  try {
    const chain = JSON.parse(localStorage.getItem(KEY_CHAIN_CLOUD) || "null");
    localStorage.removeItem(KEY_CHAIN_CLOUD);
    if (chain && (Date.now() - Number(chain.ts || 0)) < 10 * 60 * 1000 && getPat()) {
      const extra = chain.single_code ? { single_code: chain.single_code } : {};
      setTimeout(() => triggerCloudWatch(chain.mode || "watch_only", extra), 500);
    }
  } catch (_) {}
}

function pullNativeAutoLaowangIfAny() {
  try {
    if (!window.AndroidBridge || typeof window.AndroidBridge.getAutoLaowangJson !== "function") return;
    const raw = window.AndroidBridge.getAutoLaowangJson();
    if (!raw || raw.length < 6) return;
    const obj = JSON.parse(raw);
    if (!obj || !obj.map) return;
    const byCode = {};
    (STATE.rows || []).forEach(r => { byCode[String(r.code).trim()] = r; });
    const lwMap = getLocalLwMap();
    let changed = 0;
    Object.entries(obj.map).forEach(([c, v]) => {
      const r = byCode[c];
      if (!r || !v || !v.ts) return;
      if (!r.lw_ts || String(v.ts) > String(r.lw_ts)) {
        r.lw_mingpan = v.mp; r.lw_anpan = v.ap; r.lw_ts = v.ts;
        lwMap[c] = { mp: v.mp, ap: v.ap, ts: v.ts };
        recalcRowAfterLaowangJs(r);
        changed++;
      }
    });
    if (changed > 0) {
      saveLocalLwMap(lwMap);
      if (isModalOrInputBusy()) { PENDING_BG_REDRAW = true; }
      else { renderAll(); if (OPEN_CODE && byCode[OPEN_CODE]) openStockDetail(OPEN_CODE, OPEN_VIEW_SYS, { preserveScroll: true }); }
    }
  } catch (_) {}
}

function resolveNameToMainboardCode(token) {
  return new Promise(resolve => {
    const t = String(token || "").trim();
    if (/^(?:60|00)\d{4}$/.test(t)) return resolve({ code: t, name: t });
    const sc = document.createElement("script");
    let done = false;
    const fin = v => { if (done) return; done = true; clearTimeout(tm); try { sc.remove(); } catch (_) {} resolve(v); };
    const tm = setTimeout(() => fin(null), 3500);
    sc.onload = () => {
      try {
        const raw = String(window.v_hint || "");
        const items = raw.split("^");
        for (let i = 0; i < items.length; i++) {
          const p = items[i].split("~");
          if (p.length >= 3) {
            const mkt = String(p[0] || "").toLowerCase();
            const c = String(p[1] || "").trim();
            const nm = decodeURIComponent(p[2].replace(/\\u([0-9a-fA-F]{4})/g, (_, h) => String.fromCharCode(parseInt(h, 16))));
            if ((mkt === "sh" || mkt === "sz") && /^(?:60|00)\d{4}$/.test(c)) return fin({ code: c, name: nm || c });
          }
        }
      } catch (_) {}
      fin(null);
    };
    sc.onerror = () => fin(null);
    sc.src = `https://smartbox.gtimg.cn/s3/?v=2&q=${encodeURIComponent(t)}&t=gp&_=${Date.now()}`;
    document.head.appendChild(sc);
  });
}

function buildPendingCalcCardHtml(code, name) {
  return `
    <div class="pending-calc-box" data-html2canvas-ignore="true">
      <div class="pc-t">⚡ 正在手机本地 1 秒极速计算 ${esc(name || code)} 的300日筹码峰与压撑体检...</div>
      <div class="pc-s">首次拉取历史K线后将永久缓存，盘中再看只更新今日1根K线，彻底告别2分钟等待！</div>
      <div class="pending-calc-acts">
        <button type="button" class="btn btn-blue" id="btnCloudCalcOne" onclick="triggerSingleStockCloudCalc('${esc(code)}')">☁️ 单票云端补算四核精标</button>
      </div>
    </div>
  `;
}

function fetchSingleQtLive(code) {
  return new Promise(resolve => {
    const c = String(code || "").trim();
    const sym = getPrefix(c) + c;
    const sc = document.createElement("script");
    let done = false;
    const fin = v => { if (done) return; done = true; clearTimeout(tm); try { sc.remove(); } catch (_) {} resolve(v); };
    const tm = setTimeout(() => fin(null), 3500);
    sc.charset = "gbk";
    sc.onload = () => {
      try {
        const raw = window["v_" + sym];
        if (raw) {
          const p = raw.split("~");
          if (p.length >= 45) {
            const px = parseFloat(p[3]) || 0, prevC = parseFloat(p[4]) || 0;
            const chg = (px > 0 && prevC > 0) ? Math.round(((px - prevC) / prevC * 100) * 100) / 100 : 0;
            const tsStr = String(p[30] || "");
            const dStr = (tsStr.length >= 8 && /^\d{8}/.test(tsStr)) ? `${tsStr.slice(0, 4)}-${tsStr.slice(4, 6)}-${tsStr.slice(6, 8)}` : "";
            return fin({
              code: c, name: (p[1] || c).trim(), price: px, change_pct: chg,
              open: parseFloat(p[5]) || px, high: parseFloat(p[33]) || px, low: parseFloat(p[34]) || px, vol: parseFloat(p[6]) || 0, date: dStr,
              amt_wan: parseFloat(p[37]) || 0, hsl: isNaN(parseFloat(p[38])) ? null : parseFloat(p[38]),
              mv: parseFloat(p[44]) || 0,
            });
          }
        }
      } catch (_) {}
      fin(null);
    };
    sc.onerror = () => fin(null);
    sc.src = `https://qt.gtimg.cn/q=${sym}&_=${Date.now()}`;
    document.head.appendChild(sc);
  });
}

let CLOUD_POLL_TIMER = null;
async function triggerSingleStockCloudCalc(code) {
  if (!requirePat()) return;
  const c = String(code || "").trim();
  const btn = document.getElementById("btnCloudCalcOne");
  if (btn) { btn.disabled = true; btn.textContent = "⏳ 已通知云端计算中..."; }
  try {
    await triggerCloudWatch("watch_only", { single_code: c });
    showToast(`🚀 云端正在为 <b>${esc(c)}</b> 计算评分、筹码峰与双视角4联图，约 1 分钟后自动刷出！`, "busy", 0);
    if (CLOUD_POLL_TIMER) { clearInterval(CLOUD_POLL_TIMER); CLOUD_POLL_TIMER = null; }
    let tries = 0;
    CLOUD_POLL_TIMER = setInterval(async () => {
      tries++;
      if (tries > 12) { clearInterval(CLOUD_POLL_TIMER); CLOUD_POLL_TIMER = null; return; }
      try {
        if (getPat() && REPO) {
          const g1 = await ghGetJson("docs/data.json");
          if (g1 && g1.data && Array.isArray(g1.data.rows)) {
            const hit = g1.data.rows.find(x => String(x.code || "").trim() === c && !x.need_calc);
            if (hit) {
              clearInterval(CLOUD_POLL_TIMER); CLOUD_POLL_TIMER = null;
              STATE = g1.data;
              const g2 = await ghGetJson("docs/charts.json").catch(() => null);
              if (g2 && g2.data) { CHARTS_MAP = g2.data; CHARTS_LOADED = true; }
              mergeLocalCachesIntoState();
              renderAll();
              if (OPEN_CODE === c) openStockDetail(c, OPEN_VIEW_SYS, { preserveScroll: true });
              showToast(`✅ <b>${esc(hit.name)}(${esc(c)})</b> 云端评分、筹码峰与4联图已全部刷新到位！`, "done", 4500);
            }
          }
        }
      } catch (_) {}
    }, 12000);
  } catch (e) {
    if (btn) { btn.disabled = false; btn.textContent = "☁️ 立即云端算图与深度体检"; }
  }
}

function clearDiagSearchInput() {
  const inp = document.getElementById("diagSearchInput");
  if (inp) inp.value = "";
  const st = document.getElementById("diagStudioStatus");
  if (st) { st.className = "dsb-status"; st.textContent = ""; }
}

async function submitDiagStudio() {
  const inp = document.getElementById("diagSearchInput");
  const raw = String((inp && inp.value) || "").trim();
  const tokens = raw.split(/[\s,，、;；\r\n]+/).map(x => x.trim()).filter(Boolean);
  if (!tokens.length) {
    showToast("ℹ️ 请先在上方输入框里填入沪深主板股票名称或 6 位代码（60xxxx / 00xxxx）", "warn", 3200);
    return;
  }

  const btn = document.getElementById("btnRunDiagStudio");
  const stEl = document.getElementById("diagStudioStatus");
  const t0 = Date.now();
  if (btn) { btn.disabled = true; btn.textContent = "⏳ 并发秒诊中..."; }
  if (stEl) { stEl.className = "dsb-status show"; stEl.textContent = `⏳ 正在并发识别并全维计算 ${tokens.length} 只股票（行情 + 240日K线 + 300日筹码 + 六维诊分）…`; }

  const rawHits = await Promise.all(tokens.map(tk => resolveNameToMainboardCode(tk)));
  const resolved = [], seen = new Set();
  rawHits.forEach(hit => { if (hit && !seen.has(hit.code)) { seen.add(hit.code); resolved.push(hit); } });

  if (!resolved.length) {
    if (btn) { btn.disabled = false; btn.textContent = "🚀 立即诊股"; }
    if (stEl) { stEl.className = "dsb-status"; stEl.textContent = ""; }
    return showToast("⚠️ 未识别到合规沪深主板股（仅支持 60xxxx / 00xxxx）", "warn", 4000);
  }

  const liveInfos = await Promise.all(resolved.map(it => fetchSingleQtLive(it.code)));
  const wMap = getLocalWatchMap();
  const existSet = new Set((STATE.rows || []).map(x => String(x.code || "").trim()));
  DIAG_RECENT_SET = new Set();

  resolved.forEach((it, idx) => {
    const qt = liveInfos[idx] || {};
    const finalName = qt.name || it.name || it.code;
    clearSoldTombstone(it.code);
    DIAG_RECENT_SET.add(it.code);
    wMap[it.code] = { code: it.code, name: finalName, price: qt.price || 0, change_pct: qt.change_pct || 0, mv: qt.mv || 0, hsl: qt.hsl, amt_wan: qt.amt_wan || 0 };
    if (!existSet.has(it.code)) {
      STATE.rows.unshift(buildInstantWatchRow(it.code, finalName, wMap[it.code]));
      existSet.add(it.code);
    }
  });
  saveLocalWatchMap(wMap);

  await Promise.all(resolved.map((it, idx) => hydrateStockLocalFast(it.code, false, liveInfos[idx]).catch(() => null)));

  if (btn) { btn.disabled = false; btn.textContent = "🚀 立即诊股"; }
  if (inp) { inp.value = ""; try { inp.blur(); } catch (_) {} }
  const sec = ((Date.now() - t0) / 1000).toFixed(1);

  ACTIVE_ROOM = "diag";
  SUB_FILTER.diag = "all";
  HUB_WATCH_OPEN = true;
  renderAll();

  const sortedCodes = getRoomRows("diag").map(x => String(x.code || "").trim()).filter(Boolean);
  DETAIL_NAV_CODES = sortedCodes;

  if (resolved.length === 1) {
    if (stEl) { stEl.className = "dsb-status show"; stEl.textContent = `✅ ${resolved[0].name}(${resolved[0].code}) ${sec}秒诊完，已直开独立评价页！`; }
    openStockDetail(resolved[0].code, "sys1", { forceDiagMode: true });
    showToast(`⚡ ${esc(resolved[0].name)} 已在 ${sec} 秒内算完诊股分、筹码峰与全套走势图！`, "done", 3400);
  } else {
    if (stEl) { stEl.className = "dsb-status show"; stEl.textContent = `✅ ${resolved.length} 只股票已在 ${sec} 秒内全部并发算完！下方已按「诊 XX」从高到低排好红黑榜，点任意一只可顶部连翻查看。`; }
    showToast(`🏆 一次性 ${sec} 秒诊完 <b>${resolved.length}</b> 只股！已按诊分从高到低排榜，点任一只可「下一只 ➡」连翻！`, "done", 4800);
  }

  if (getPat() && REPO) {
    const today = String(STATE.trade_date || getBjNow().date);
    ghUpdateJson("stock_pool.json", pool => {
      const list = Array.isArray(pool) ? pool : [];
      const ex = new Set(list.map(x => String(x.code).trim()));
      resolved.forEach((it, idx) => {
        const qt = liveInfos[idx] || {};
        if (!ex.has(it.code)) list.unshift({ code: it.code, name: qt.name || it.name || it.code, group: "手动自选", source: "manual", added_date: today });
      });
      return list;
    }, `诊股工作台批量加入 ${resolved.map(x => x.code).join(",")}`, []).catch(() => {});
  }
}

function openClearAllDiagModal() {
  const targets = (STATE.rows || []).filter(r => isWatchlistOnly(r) && !isHolding(r)).map(r => String(r.code).trim());
  if (!targets.length) return showToast("ℹ️ 当前没有可清空的非持仓诊股", "warn", 2600);
  PENDING_DEL_CODES = targets;
  document.getElementById("delConfirmText").innerHTML = `确定一键清空诊股工作台里的 <b>${targets.length}</b> 只非持仓诊股吗？（不影响实盘持仓与双系统精选）`;
  openModal("deleteModal");
}

function updateSelectUI() {
  const cnt = SELECTED_CODES.size;
  document.querySelectorAll(".js-batch-del-btn").forEach(btn => {
    btn.textContent = cnt > 0 ? `🗑️ 删选中(${cnt})` : "🗑️ 删选中";
    btn.classList.toggle("has-sel", cnt > 0);
  });
  const vis = getRoomRows(ACTIVE_ROOM);
  const ca = document.getElementById("chkAll");
  if (ca) ca.checked = vis.length > 0 && vis.every(r => SELECTED_CODES.has(String(r.code).trim()));
}
function toggleRowSelect(code, chk) {
  const c = String(code).trim();
  if (chk) SELECTED_CODES.add(c); else SELECTED_CODES.delete(c);
  updateSelectUI();
}
function toggleSelectAll(chk) {
  getRoomRows(ACTIVE_ROOM).forEach(r => { const c = String(r.code).trim(); if (chk) SELECTED_CODES.add(c); else SELECTED_CODES.delete(c); });
  document.querySelectorAll(".row-chk").forEach(el => { el.checked = chk; });
  updateSelectUI();
}
function openSingleDelete(code, name) {
  if (!requirePat()) return;
  PENDING_DEL_CODES = [String(code).trim()];
  document.getElementById("delConfirmText").innerHTML = `确定手动移出 <b>${esc(name)}(${esc(code)})</b> 吗？`;
  openModal("deleteModal");
}
function openBatchDeleteModal() {
  if (!requirePat()) return;
  const list = Array.from(SELECTED_CODES);
  if (!list.length) return showToast("ℹ️ 请先勾选左侧方框再删除", "warn", 2600);
  PENDING_DEL_CODES = list;
  document.getElementById("delConfirmText").innerHTML = `确定手动移出选中的 <b>${list.length}</b> 只股票吗？`;
  openModal("deleteModal");
}
async function executeDelete() {
  if (!PENDING_DEL_CODES.length) return closeModal("deleteModal");
  const delSet = new Set(PENDING_DEL_CODES);
  closeModal("deleteModal");
  const _wmDel = getLocalWatchMap(); delSet.forEach(c => { markSoldTombstone(c); SELECTED_CODES.delete(c); delete _wmDel[c]; }); saveLocalWatchMap(_wmDel);
  STATE.rows = (STATE.rows || []).filter(r => !delSet.has(String(r.code).trim()));
  if (OPEN_CODE && delSet.has(OPEN_CODE)) closeDetailModal();
  renderAll();
  showToast(`⏳ 正在从云端移出 ${delSet.size} 只股票...`, "busy");
  try {
    await ghUpdateJson("stock_pool.json", pool => (Array.isArray(pool) ? pool.filter(x => !delSet.has(String(x.code).trim())) : []), `手动移出 ${delSet.size} 只股票`, []);
    await ghUpdateJson("holdings.json", obj => { const mp = (obj && typeof obj === "object" && !Array.isArray(obj)) ? Object.assign({}, obj) : {}; delSet.forEach(c => delete mp[c]); return mp; }, `同步清理持仓 ${delSet.size} 只`, {});
    await persistStateToGitHub();
    showToast(`✅ 已手动移出 ${delSet.size} 只股票并同步云端！`, "done", 3500);
  } catch (e) { showToast(`⚠️ 云端删除失败：${esc(e.message)}`, "err", 4500); }
  PENDING_DEL_CODES = [];
}


const SECTOR_KEYWORDS_JS = [
  ["白酒", "酿酒", "茅台", "五粮液", "消费"],
  ["半导体", "芯片", "光刻", "存储", "封测", "集成电路", "晶圆", "元件", "电子", "PCB", "算力", "AI", "人工智能"],
  ["煤炭", "焦煤", "焦炭", "电力", "电网", "特高压", "核电", "水电", "能源"],
  ["医药", "中药", "创新药", "生物制药", "医疗器械", "集采", "医保", "CXO"],
  ["汽车", "新能源车", "智能驾驶", "自动驾驶", "锂电池", "固态电池", "储能", "光伏", "风电"],
  ["房地产", "地产", "楼市", "房贷", "城中村", "建材", "水泥"],
  ["银行", "券商", "证券", "保险", "降准", "降息", "流动性", "金融"],
  ["有色", "黄金", "铜", "铝", "稀土", "小金属", "锂矿", "金属"],
  ["石油", "油气", "石化", "化工", "化学制品", "涨价", "天然气", "燃气"],
  ["军工", "航天", "航空", "低空经济", "商业航天", "船舶", "国防"],
  ["通信", "5G", "光模块", "CPO", "算力网络", "卫星互联网"],
  ["计算机", "软件", "信创", "鸿蒙", "大模型", "数据要素", "机器人", "人形机器人"],
  ["传媒", "游戏", "影视", "短剧", "广告"],
  ["机械", "自动化", "工程机械", "工业母机", "装备"],
];
const NEWS_BAD_RE = /立案|调查|证监会处罚|退市|ST|业绩预亏|业绩下滑|亏损|暴雷|大额减持|拟减持|清仓减持|质押爆仓|停产|事故|问询函|警示函|违约|被执行|反倾销|加征关税|制裁|实体清单|降价|需求疲软|解禁|跌停|暴跌|下调评级/;
const NEWS_GOOD_RE = /业绩预增|净利润.*增|翻倍|大涨|涨停|回购|增持|重大合同|中标|订单|获批|突破|新药|量产|供不应求|提价|涨价|降准|降息|万亿|政策支持|政策扶持|重磅利好|算力大单|战略合作|分红/;
const NEWS_MACRO_RE = /央行|国务院|证监会|财政部|降准|降息|政治局|美联储|关税|停牌|印花税|平准基金|特别国债|社融|CPI|PMI|重磅利好|黑天鹅/;

function getDismissedNewsMap() {
  try {
    const obj = JSON.parse(localStorage.getItem(KEY_DISMISSED_NEWS) || "{}");
    const now = Date.now(), clean = {};
    Object.entries(obj || {}).forEach(([k, ts]) => { if ((now - Number(ts || 0)) < 3 * 86400 * 1000) clean[k] = ts; });
    return clean;
  } catch (_) { return {}; }
}
function saveDismissedNewsMap(mp) {
  try { localStorage.setItem(KEY_DISMISSED_NEWS, JSON.stringify(mp || {})); } catch (_) {}
}
function buildUserThemeIndex() {
  const rows = STATE.rows || [];
  const stocks = [];
  const themes = new Map(); // kw -> Set(stockName)
  const addKw = (kw, stkName) => {
    const k = String(kw || "").replace(/[ⅠⅡ\s]|行业$/g, "").trim();
    if (k.length < 2) return;
    if (!themes.has(k)) themes.set(k, new Set());
    themes.get(k).add(stkName);
  };
  rows.forEach(r => {
    const code = String(r.code || "").trim();
    const name = String(r.name || "").trim();
    if (!code) return;
    stocks.push({ code, name, isHold: isHolding(r), ind: String(r.real_industry || "").trim() });
    if (r.real_industry) {
      addKw(r.real_industry, name);
      SECTOR_KEYWORDS_JS.forEach(grp => {
        if (grp.some(g => r.real_industry.includes(g) || g.includes(r.real_industry.replace(/[ⅠⅡ]/g, "")))) {
          grp.forEach(g => addKw(g, name));
        }
      });
    }
    const concepts = (r.profile && Array.isArray(r.profile.concepts)) ? r.profile.concepts : [];
    concepts.slice(0, 8).forEach(cp => addKw(cp, name));
  });
  return { stocks, themes };
}

function classifyRelevantNews(rawList) {
  const dismissed = getDismissedNewsMap();
  const idx = buildUserThemeIndex();
  const nowMs = Date.now();
  const seen = new Set();
  const out = [];

  (rawList || []).forEach(it => {
    if (!it || typeof it !== "object") return;
    const title = String(it.title || it.text || it.content || "").replace(/<[^>]+>/g, "").trim();
    if (title.length < 8) return;
    const tsMs = Number(it.ts_ms || 0);
    // 自动过滤超过 24 小时的陈旧过期新闻
    if (tsMs > 0 && (nowMs - tsMs) > 24 * 3600 * 1000) return;
    const key = String(it.id || `${it.time_hm || ""}|${title.slice(0, 32)}`);
    if (dismissed[key] || seen.has(key)) return;
    seen.add(key);

    // 1) 精确匹配池内股票（名称/代码）
    const matchedStocks = [];
    idx.stocks.forEach(st => {
      if (it.code === st.code || title.includes(st.code) || (st.name.length >= 2 && title.includes(st.name))) {
        matchedStocks.push(st);
      }
    });
    // 2) 精确匹配池内题材/行业
    const matchedThemes = [];
    const relStockSet = new Set(matchedStocks.map(s => s.name));
    idx.themes.forEach((stkSet, kw) => {
      if (title.includes(kw)) {
        matchedThemes.push(kw);
        stkSet.forEach(sn => relStockSet.add(sn));
      }
    });
    const isMacro = (it.kind === "black_swan" && !it.code) || (NEWS_MACRO_RE.test(title) && (NEWS_BAD_RE.test(title) || NEWS_GOOD_RE.test(title)));

    // 核心铁律：与我题材、股票、重大宏观完全无关的废新闻直接过滤掉！
    if (!matchedStocks.length && !matchedThemes.length && !isMacro) return;

    // 3) 判定利好 / 利空 / 中性催化
    let sentiment = "mid";
    if (it.kind === "black_swan" || NEWS_BAD_RE.test(title)) sentiment = "bad";
    else if (it.kind === "super_good" || NEWS_GOOD_RE.test(title)) sentiment = "good";

    const hasHold = matchedStocks.some(s => s.isHold);
    let badge = "";
    let advice = "";
    const targetTag = matchedStocks.length
      ? `个股【${matchedStocks.slice(0, 3).map(s => s.name).join("、")}】`
      : (matchedThemes.length ? `题材【${matchedThemes.slice(0, 2).join("·")}】→ 涉及 ${Array.from(relStockSet).slice(0, 3).join("、")}` : "全盘宏观");

    if (sentiment === "bad") {
      badge = hasHold ? "🦢 持仓利空警报" : (matchedStocks.length ? "🔴 个股利空" : (matchedThemes.length ? "🔴 题材利空" : "⛈️ 宏观黑天鹅"));
      advice = hasHold
        ? `对 ${targetTag} 构成明显利空！持仓请紧盯分时均价与硬止损，优先反抽避险。`
        : `对 ${targetTag} 构成利空扰动，相关备选股暂缓低吸、严防补跌。`;
    } else if (sentiment === "good") {
      badge = hasHold ? "🔥 持仓重磅利好" : (matchedStocks.length ? "🟢 个股利好" : (matchedThemes.length ? "🟢 题材利好" : "☀️ 宏观重磅利好"));
      advice = hasHold
        ? `对 ${targetTag} 构成直接利好催化！持仓开启防卖飞格局，不破支撑不轻易下车。`
        : `对 ${targetTag} 构成利好催化！若走势和老王暗盘同步配合，重点留意低吸拐点（勿盲追脉冲）。`;
    } else {
      badge = matchedStocks.length ? "🔵 个股动态" : "🔵 题材催化";
      advice = `关联 ${targetTag}，留意盘口资金承接变化，看完可直接点击右上角删除。`;
    }

    out.push({
      key, title, sentiment, badge, advice,
      time_hm: String(it.time_hm || it.time || getBjNow().hm).slice(-8),
      source: String(it.source || "实时电报"),
      stocks: matchedStocks.slice(0, 3),
      prio: (hasHold && sentiment === "bad" ? 100 : (hasHold ? 85 : (matchedStocks.length ? 75 : (sentiment !== "mid" ? 65 : 50)))),
    });
  });

  out.sort((a, b) => b.prio - a.prio);
  return out.slice(0, 40);
}

function renderNewsUI() {
  const dot = document.getElementById("newsUnreadDot");
  const topBtn = document.getElementById("btnTopNews");
  const bar = document.getElementById("newsBar");
  const cnt = NEWS_ITEMS.length;
  const hasBad = NEWS_ITEMS.some(x => x.sentiment === "bad");

  if (dot) {
    dot.textContent = String(cnt);
    dot.className = cnt > 0 ? "news-dot show" : "news-dot";
  }
  if (topBtn) {
    topBtn.className = cnt > 0 && hasBad ? "top-chip news-hot" : "top-chip";
  }
  if (bar) {
    if (!cnt) {
      bar.className = "news-bar";
      bar.innerHTML = "";
    } else {
      const top = NEWS_ITEMS[0];
      bar.className = `news-bar show ${top.sentiment === "good" ? "good" : (top.sentiment === "mid" ? "mix" : "")}`;
      bar.innerHTML = `
        <span style="min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${esc(top.badge)}：${esc(top.title)}${cnt > 1 ? ` （共${cnt}条相关，点此查看）` : ""}</span>
        <button type="button" class="news-bar-x" onclick="event.stopPropagation();dismissNewsItem('${esc(top.key)}')">✓ 已读删</button>
      `;
    }
  }

  const listEl = document.getElementById("newsListWrap");
  if (!listEl) return;
  const vis = NEWS_FILTER === "all" ? NEWS_ITEMS : NEWS_ITEMS.filter(x => x.sentiment === NEWS_FILTER);
  if (!vis.length) {
    listEl.innerHTML = `<div style="text-align:center;padding:28px 12px;color:#64748b;font-size:12.6px;">🎉 暂无未读的题材/个股相关新闻（与你无关的杂讯已自动过滤，已看过的已自动清理）。</div>`;
    return;
  }
  listEl.innerHTML = vis.map(it => `
    <div class="news-item ${it.sentiment}">
      <div class="ni-top">
        <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
          <span class="ni-badge ${it.sentiment}">${esc(it.badge)}</span>
          <span class="ni-time">${esc(it.source)} · ${esc(it.time_hm)}</span>
        </div>
        <button type="button" class="ni-del" onclick="dismissNewsItem('${esc(it.key)}')">✓ 看完删除</button>
      </div>
      <div class="ni-title">${esc(it.title)}</div>
      <div class="ni-rel">${esc(it.advice)}</div>
      ${it.stocks.length ? `<div>${it.stocks.map(s => `<button type="button" class="ni-stk-link" onclick="closeModal('newsModal');openStockDetail('${esc(s.code)}','sys1')">直达 ${esc(s.name)}(${esc(s.code)}) →</button>`).join("")}</div>` : ""}
    </div>
  `).join("");
}

function setNewsFilter(f) {
  NEWS_FILTER = f || "all";
  ["all", "bad", "good"].forEach(k => {
    const b = document.getElementById(`nf${k[0].toUpperCase() + k.slice(1)}`);
    if (b) b.classList.toggle("active", NEWS_FILTER === k);
  });
  renderNewsUI();
}
function openNewsModal() {
  renderNewsUI();
  openModal("newsModal");
  loadNewsRadar(false);
}
function dismissNewsItem(key) {
  const mp = getDismissedNewsMap();
  mp[key] = Date.now();
  saveDismissedNewsMap(mp);
  NEWS_ITEMS = NEWS_ITEMS.filter(x => x.key !== key);
  renderNewsUI();
  showToast("✅ 已标记已读并从列表移除", "done", 1800);
}
function clearAllReadNews() {
  if (!NEWS_ITEMS.length) return showToast("ℹ️ 当前没有待清理新闻", "warn", 2000);
  const mp = getDismissedNewsMap();
  const now = Date.now();
  NEWS_ITEMS.forEach(x => { mp[x.key] = now; });
  saveDismissedNewsMap(mp);
  NEWS_ITEMS = [];
  renderNewsUI();
  showToast("🧹 已清空全部已看题材新闻！", "done", 2400);
}

async function loadNewsRadar(manual = false) {
  if (manual) showToast("📰 正在拉取最新财联社/市场实时电报并按题材过滤…", "busy");
  const rawAll = [];
  // 1) 优先读取安卓 APP v1.2.0 后台 60 秒直连缓存的财联社 7×24 实时电报
  try {
    if (window.AndroidBridge && typeof window.AndroidBridge.getClsNewsJson === "function") {
      const arr = JSON.parse(window.AndroidBridge.getClsNewsJson() || "[]");
      if (Array.isArray(arr)) arr.forEach(x => rawAll.push(x));
    }
  } catch (_) {}
  // 2) 合并云端 news_radar.json
  try {
    const resp = await fetch("./news_radar.json?_=" + Date.now(), { cache: "no-store" });
    if (resp.ok) {
      const d = await resp.json();
      if (d && Array.isArray(d.items)) d.items.forEach(x => rawAll.push(x));
    }
  } catch (_) {}
  // 3) 浏览器/v1.1.0 兜底：轻量 JSONP 拉取免费 7×24 实时快讯（4秒超时静默容灾）
  if (rawAll.length < 5) {
    try {
      const em = await jsonpReq("https://np-listapi.eastmoney.com/comm/web/getFastNewsList?client=web&biz=web_724&fastColumn=102&sortEnd=&pageSize=25&req_trace=1", "callback", 4000);
      const list = (em && em.data && Array.isArray(em.data.fastNewsList)) ? em.data.fastNewsList : [];
      list.forEach(it => {
        const tStr = String(it.showTime || "");
        const tsMs = tStr ? Date.parse(tStr.replace(" ", "T") + "+08:00") : Date.now();
        rawAll.push({
          id: "EM_" + String(it.code || it.id || tStr),
          title: String(it.title || it.summary || "").trim(),
          time_hm: tStr.slice(11, 16) || getBjNow().hm,
          ts_ms: isNaN(tsMs) ? Date.now() : tsMs,
          source: "7×24实时电报",
        });
      });
    } catch (_) {}
  }

  NEWS_ITEMS = classifyRelevantNews(rawAll);
  if (!isModalOrInputBusy() || document.getElementById('newsModal').classList.contains('show')) renderNewsUI();
  if (manual) {
    showToast(NEWS_ITEMS.length ? `✅ 已刷新！筛出 <b>${NEWS_ITEMS.length}</b> 条与你题材/个股相关的有效电报` : "✅ 已刷新！当前暂无与你题材相关的未读电报", "done", 3200);
  }
}


function refreshLiveQuotes() {
  const rows = STATE.rows || [];
  const syms = ["sh000001"].concat(rows.map(r => getPrefix(r.code) + r.code));
  const sc = document.createElement("script");
  sc.charset = "gbk";
  sc.src = `https://qt.gtimg.cn/q=${syms.join(",")}&_=${Date.now()}`;
  sc.onload = () => {
    try {
      const shRaw = window["v_sh000001"];
      if (shRaw) {
        const sp = shRaw.split("~");
        if (sp.length > 32 && parseFloat(sp[3]) > 0) {
          STATE.sh_close = parseFloat(sp[3]).toFixed(2);
          STATE.sh_pct = (parseFloat(sp[32]) >= 0 ? "+" : "") + parseFloat(sp[32]).toFixed(2);
        }
      }
      rows.forEach(r => {
        const raw = window["v_" + getPrefix(r.code) + r.code];
        if (!raw) return;
        const p = raw.split("~");
        if (p.length < 39) return;
        const px = parseFloat(p[3]), prevC = parseFloat(p[4]), amtW = parseFloat(p[37]);
        if (px > 0 && prevC > 0) {
          r.price = px;
          r.change_pct = Math.round(((px - prevC) / prevC * 100) * 100) / 100;
          if (amtW > 0) { r.raw_amt_wan = amtW; r.amt_wan = amtW; }
          const hsl = parseFloat(p[38]);
          if (!isNaN(hsl) && hsl > 0) r.hsl = hsl;
          if (r.sys1_card && r.sys1_card.ruler) r.sys1_card.ruler.cur_px = px;
          if (r.sys2_card && r.sys2_card.ruler) r.sys2_card.ruler.cur_px = px;
        }
      });
      LAST_LIVE_STR = getBjNow().time;
      if (isModalOrInputBusy()) { PENDING_BG_REDRAW = true; }
      else { updateTopControls(); renderAlertRadarStrip(); renderDailyBriefPanel(); }
      rows.forEach(r => {
        const c = String(r.code || "").trim();
        const pxNow = Number(r.price || 0), chgNow = Number(r.change_pct || 0);
        document.querySelectorAll(`[data-live-px="${c}"]`).forEach(el => { el.textContent = pxNow.toFixed(2); });
        document.querySelectorAll(`[data-live-chg="${c}"]`).forEach(el => {
          el.className = (el.classList.contains("sc-chg") ? "sc-chg " : "") + (chgNow >= 0 ? "up" : "down");
          el.textContent = `${chgNow >= 0 ? "+" : ""}${chgNow.toFixed(2)}%`;
        });
        if (Number(r.hold_cost || 0) > 0 && pxNow > 0) {
          const pnlNow = (pxNow - Number(r.hold_cost)) / Number(r.hold_cost) * 100.0;
          document.querySelectorAll(`[data-live-pnl="${c}"]`).forEach(el => {
            el.className = `sc-badge ${pnlNow >= 0 ? "pnl-up" : "pnl-dn"}`;
            el.textContent = `${pnlNow >= 0 ? "+" : ""}${pnlNow.toFixed(1)}%`;
          });
        }
      });
      if (OPEN_CODE) {
        const curR = rows.find(x => String(x.code).trim() === OPEN_CODE);
        const mpEl = document.getElementById("modalLivePx");
        if (curR && mpEl) {
          const pNow = Number(curR.price || 0), cNow = Number(curR.change_pct || 0);
          mpEl.className = cNow >= 0 ? "up" : "down";
          mpEl.textContent = `${pNow.toFixed(2)} (${cNow >= 0 ? "+" : ""}${cNow.toFixed(2)}%)`;
          const ruSlot = document.getElementById("detailRulerSlot");
          if (ruSlot && pNow > 0) {
            const effRu = getEffectiveRulerForStock(curR, OPEN_VIEW_SYS, OPEN_IS_STANDALONE_DIAG);
            ruSlot.innerHTML = buildPriceRulerHtml(effRu, pNow, curR);
          }
        }
      }
    } catch (_) {}
    sc.remove();
  };
  sc.onerror = () => sc.remove();
  document.head.appendChild(sc);
}

async function syncRefreshAll(silent = false) {
  const btn = document.getElementById("btnSyncRefresh");
  if (btn) btn.disabled = true;
  const t0 = Date.now();
  if (!silent) showToast("⚡ 正在极速同步实时行情与云端最新成果…", "busy");
  try {
    refreshLiveQuotes();
    pullNativeAutoLaowangIfAny();
    let newState = null;
    if (getPat() && REPO) {
      try {
        const g1 = await ghGetJson("docs/data.json");
        if (g1 && g1.data && Array.isArray(g1.data.rows)) newState = g1.data;
      } catch (_) {}
    }
    if (!newState) {
      const r1 = await fetch("./data.json?_=" + Date.now(), { cache: "no-store" });
      if (r1.ok) {
        const d = await r1.json();
        if (d && Array.isArray(d.rows)) newState = d;
      }
    }
    let chartsReloaded = false;
    if (newState) {
      const nextTs = String(newState.tech_ts || newState.update_time || "");
      const needCharts = (!CHARTS_LOADED) || (nextTs && nextTs !== LAST_CLOUD_TECH_TS);
      STATE = newState;
      LAST_CLOUD_TECH_TS = nextTs || LAST_CLOUD_TECH_TS;
      if (needCharts) {
        if (getPat() && REPO) {
          try {
            const g2 = await ghGetJson("docs/charts.json");
            if (g2 && g2.data && typeof g2.data === "object") { CHARTS_MAP = g2.data; CHARTS_LOADED = true; chartsReloaded = true; }
          } catch (_) {}
        }
        if (!chartsReloaded) { await ensureChartsLoaded(true); chartsReloaded = true; }
      }
    }
    LAST_SYNC_STR = getBjNow().time;
    LAST_WAKE_SYNC_MS = Date.now();
    mergeLocalCachesIntoState();
    pullNativeAutoLaowangIfAny();
    loadNewsRadar(false);
    if (isModalOrInputBusy()) { PENDING_BG_REDRAW = true; }
    else {
      renderAll();
      if (OPEN_CODE) openStockDetail(OPEN_CODE, OPEN_VIEW_SYS, { preserveScroll: true });
    }
    if (!silent) {
      const sec = ((Date.now() - t0) / 1000).toFixed(1);
      showToast(chartsReloaded ? `✅ 已同步最新云端数据与全部图表（${sec}秒）` : `⚡ 极速同步成功（${sec}秒 · 图表已是最新已跳过大包）`, "done", 3200);
    }
  } catch (e) {
    if (!silent) showToast(`❌ 同步失败：${esc((e && e.message) || e)}`, "err", 5000, () => syncRefreshAll(false));
  } finally {
    if (btn) btn.disabled = false;
    updateTopControls();
  }
}

function toggleAutoLive() {
  AUTO_LIVE = !AUTO_LIVE;
  const el = document.getElementById("livePill");
  if (el) {
    el.className = `top-chip ${AUTO_LIVE ? "live-on" : "live-off"}`;
    el.textContent = AUTO_LIVE ? "🟢 15秒" : "⏸️ 暂停";
  }
  showToast(AUTO_LIVE ? "🟢 已开启 15 秒实时现价自动刷新" : "⏸️ 已暂停 15 秒自动刷新", AUTO_LIVE ? "done" : "warn", 2200);
}

// 三星 Fold8 Ultra 折叠屏展开/闭合实时无感重排（不重载、不丢状态、ECharts自动适配新宽）
let RESIZE_DEBOUNCE = null;
function handleFoldResize() {
  if (RESIZE_DEBOUNCE) clearTimeout(RESIZE_DEBOUNCE);
  RESIZE_DEBOUNCE = setTimeout(() => {
    const nowCompact = window.innerWidth < 680;
    if (nowCompact !== IS_COMPACT_VIEW) {
      IS_COMPACT_VIEW = nowCompact;
      renderTable();
    }
    try { if (INTRADAY_INST) INTRADAY_INST.resize(); } catch (_) {}
    try { if (CHIP_INST) CHIP_INST.resize(); } catch (_) {}
    try { if (ZOOM_INST) ZOOM_INST.resize(); } catch (_) {}
    ACTIVE_CHARTS.forEach(ch => { try { ch.resize(); } catch (_) {} });
  }, 160);
}
window.addEventListener("resize", handleFoldResize);
window.addEventListener("orientationchange", handleFoldResize);

// 每次切回前台自动保鲜：若离开超过 45 秒，静默拉取最新云端与实时价，一打开永远最新！
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible") {
    pullNativeAutoLaowangIfAny();
    if (Date.now() - LAST_WAKE_SYNC_MS > 45000) {
      syncRefreshAll(true);
    } else if (AUTO_LIVE) {
      refreshLiveQuotes();
    }
  }
});

(function init() {
  applySkin(ACTIVE_SKIN, true);
  updateBindBtn();
  mergeLocalCachesIntoState();
  pullNativeAutoLaowangIfAny();
  ACTIVE_ROOM = "hold";

  renderAll();
  refreshLiveQuotes();
  setTimeout(() => syncRefreshAll(true), 800);
  setTimeout(() => ensureChartsLoaded(false), 1600);
  loadNewsRadar(false);
  checkLaowangHashReturn();
  LIVE_TIMER = setInterval(() => { if (AUTO_LIVE) refreshLiveQuotes(); }, 15000);
})();


</script>
</body>
</html>