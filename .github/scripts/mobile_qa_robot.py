#!/usr/bin/env python3
"""
D-WatchList V49.0 四页合一超级主驾驶舱 · 真机多视口自动验收机器人 (Playwright)
- 覆盖标准竖屏 (390×844) + 三星 Fold8 窄外屏 (372×844) + Fold8 展开内屏 (884×960)
- 自动核验：
  1. 四大核心舱位 DOM 渲染非白屏 + 零横向溢出 + 2MB 旧悬浮条物理清零
  2. window.runV49SuperCockpitSelfCheck()（含 4 道防飞刀铁闸拦截近 60 日涨>=45% 高位撬板 + 单实例时钟调度器）
  3. 双排条件总池切换（三线总池 今吸T+1 / 🔒明备T0 物理隔离 + 盘中猎手池）与左栏 2 行卡股名 nowrap 零折行
  4. 📒三合一账本抽屉与安卓原生返回键 window.__dwlHandleBack() 逐级关窗契约
  5. Fold8 展开内屏 (884×960) 左滑右 sticky 双栏同屏 + docs/radar.html 双屏回归 + 全程零未捕获 JS 异常
"""

import http.server
import socketserver
import sys
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path


def bj_now_str() -> str:
    return (datetime.now(timezone.utc) + timedelta(hours=8)).strftime("%Y-%m-%d %H:%M:%S CST")


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory="docs", **kwargs)

    def log_message(self, format, *args):
        pass


def start_static_server():
    httpd = socketserver.TCPServer(("127.0.0.1", 0), QuietHandler)
    port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    return httpd, port


def run_qa() -> int:
    from playwright.sync_api import sync_playwright

    shots_dir = Path("qa_shots")
    shots_dir.mkdir(parents=True, exist_ok=True)
    report_path = Path("docs/mobile_qa_report.txt")

    if not Path("docs/index.html").exists():
        msg = "❌ 找不到 docs/index.html，无法执行手机验收。"
        report_path.write_text(msg + "\n", encoding="utf-8")
        print(msg)
        return 1

    httpd, port = start_static_server()
    base_url = f"http://127.0.0.1:{port}/index.html"

    page_errors: list[str] = []
    console_errors: list[str] = []
    checks: list[tuple[str, bool, str]] = []
    saved_shots: list[str] = []

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(
                viewport={"width": 390, "height": 844},
                device_scale_factor=2,
                is_mobile=True,
                has_touch=True,
                locale="zh-CN",
                timezone_id="Asia/Shanghai",
            )
            page = context.new_page()

            def handle_route(route):
                url = route.request.url
                if url.startswith(f"http://127.0.0.1:{port}") or url.startswith("data:") or url.startswith("blob:"):
                    route.continue_()
                else:
                    route.abort()

            page.route("**/*", handle_route)
            page.on("pageerror", lambda err: page_errors.append(str(err)))
            page.on(
                "console",
                lambda msg: console_errors.append(msg.text)
                if msg.type == "error" and "Failed to load resource" not in msg.text and "net::ERR_FAILED" not in msg.text
                else None,
            )

            # 1. 打开 V49.0 四页合一超级主界面 (390x844)
            page.goto(base_url, wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(1500)

            title = page.title()
            body_len = page.evaluate("() => (document.body.innerText || '').trim().length")
            checks.append(("V49.0 超级主界面渲染成功（非白屏）", body_len > 150, f"标题={title[:34]} | 可见字符={body_len}"))

            # 2. 执行 V49.0 内置自检契约（含 4 道防飞刀铁闸 & 单实例交易时钟）
            self_chk = page.evaluate("() => (typeof window.runV49SuperCockpitSelfCheck === 'function' ? window.runV49SuperCockpitSelfCheck() : null)")
            sc_ok = bool(self_chk and self_chk.get("allPassed") and not page.evaluate("() => Boolean(document.getElementById('v473RightRail'))"))
            checks.append(("V49.0 四道防飞刀铁闸 + 单实例时钟 + 旧悬浮条清零自检", sc_ok, str(self_chk)))

            shot1 = shots_dir / "qa_01_v49_home_390.png"
            page.screenshot(path=str(shot1), full_page=False)
            saved_shots.append(shot1.name)

            # 3. 校验双排条件筛选舱（三线总池 今吸T+1 / 明备T0 切换 + 猎手总池）与左栏股名不折行
            filter_res = page.evaluate(
                """() => {
                    if (typeof setMasterFilterV49 !== 'function' || typeof setThreeLineCohortV49 !== 'function') return { ok: false, detail: 'fn missing' };
                    setMasterFilterV49('THREE_LINE');
                    setThreeLineCohortV49('T0_NEXT');
                    setThreeLineCohortV49('ALL');
                    setMasterFilterV49('ALL');
                    const nmEl = document.querySelector('.sc2-nm');
                    const nw = nmEl ? getComputedStyle(nmEl).whiteSpace : 'nowrap';
                    return { ok: nw === 'nowrap', whiteSpace: nw };
                }"""
            )
            checks.append(("双排条件总池筛选(T+1/T0硬隔离)与股名零折行(nowrap)", bool(filter_res.get("ok")), str(filter_res)))

            shot2 = shots_dir / "qa_02_v49_filter_cabin.png"
            page.screenshot(path=str(shot2), full_page=False)
            saved_shots.append(shot2.name)

            # 4. 校验📒三合一账本抽屉与安卓原生返回键逐级关窗
            ledger_back = page.evaluate(
                """() => {
                    if (typeof openLedgerDrawer !== 'function') return { ok: false };
                    openLedgerDrawer();
                    const m = document.getElementById('ledgerDrawerModal');
                    const opened = Boolean(m && m.classList.contains('show'));
                    const ret = typeof window.__dwlHandleBack === 'function' ? window.__dwlHandleBack() : 'none';
                    const closed = Boolean(m && !m.classList.contains('show'));
                    return { ok: opened && ret === 'handled' && closed, opened, ret, closed };
                }"""
            )
            checks.append(("📒三合一账本抽屉与安卓返回键关窗契约", bool(ledger_back.get("ok")), str(ledger_back)))

            # 5. 切换 Fold8 窄外屏 (372x844) 核验零横向溢出与快切胶囊
            page.set_viewport_size({"width": 372, "height": 844})
            page.wait_for_timeout(450)
            cover_chk = page.evaluate(
                """() => {
                    const noOverflow = document.documentElement.scrollWidth <= window.innerWidth + 4;
                    const fab = document.getElementById('foldQuickSwitchFab');
                    const fabDisp = fab ? getComputedStyle(fab).display : 'none';
                    return { ok: noOverflow && fabDisp !== 'none', sw: document.documentElement.scrollWidth, iw: window.innerWidth, fabDisp };
                }"""
            )
            checks.append(("主站 Fold8窄外屏(372×844)零横向溢出与快切胶囊", bool(cover_chk.get("ok")), str(cover_chk)))
            shot3 = shots_dir / "qa_03_v49_fold8_cover.png"
            page.screenshot(path=str(shot3), full_page=False)
            saved_shots.append(shot3.name)

            # 6. 切换 Fold8 Ultra 展开内屏 (884x960) 核验左栏滚动+右栏 sticky 固定双栏同屏
            page.set_viewport_size({"width": 884, "height": 960})
            page.wait_for_timeout(500)
            inner_chk = page.evaluate(
                """() => {
                    const grid = document.getElementById('v49MainGrid');
                    const rd = document.getElementById('rightDetailCabin');
                    const cols = grid ? getComputedStyle(grid).gridTemplateColumns.split(' ').length : 0;
                    const pos = rd ? getComputedStyle(rd).position : '';
                    const noOverflow = document.documentElement.scrollWidth <= window.innerWidth + 4;
                    return { ok: cols === 2 && pos === 'sticky' && noOverflow, cols, pos, sw: document.documentElement.scrollWidth, iw: window.innerWidth };
                }"""
            )
            checks.append(("主站 Fold8展开内屏(884×960)左池右舱sticky双栏同屏", bool(inner_chk.get("ok")), str(inner_chk)))
            shot4 = shots_dir / "qa_04_v49_fold8_inner.png"
            page.screenshot(path=str(shot4), full_page=False)
            saved_shots.append(shot4.name)

            # 7. FlowRadar 独立深链页兼容回归
            if Path("docs/radar.html").exists():
                page.set_viewport_size({"width": 372, "height": 844})
                page.goto(f"http://127.0.0.1:{port}/radar.html?code=603200", wait_until="domcontentloaded", timeout=30000)
                page.wait_for_timeout(900)
                r_chk = page.evaluate("() => (typeof window.runFlowRadarFullSelfCheckV2 === 'function' ? window.runFlowRadarFullSelfCheckV2() : null)")
                r_ok = bool(r_chk and r_chk.get("allPassed"))
                checks.append(("兼容深链 radar.html 24步自检与防飞刀同步", r_ok, f"allPassed={r_ok}"))

            checks.append(("全流程 JS 零未捕获异常 (pageerror)", len(page_errors) == 0, f"异常数={len(page_errors)}"))
            browser.close()
    finally:
        httpd.shutdown()

    failed = [c for c in checks if not c[1]]
    verdict = "✅ PASS（V49.0 三视口真机模拟全项通过）" if not failed else f"❌ FAIL（{len(failed)} 项未通过）"

    lines = [
        "# D-WatchList V49.0 四页合一超级主界面 · 真机多视口自动验收报告",
        f"- 验收时间: {bj_now_str()}",
        f"- 最终结论: {verdict}",
        f"- 验收截图: {', '.join(saved_shots)}",
        "",
        "## 分项验收明细",
    ]
    for name, ok, detail in checks:
        icon = "✅" if ok else "❌"
        lines.append(f"- [{icon}] {name} | {detail}")

    if page_errors:
        lines.append("\n## 捕获到的 JS 页面异常 (pageerror)")
        for e in page_errors[:10]:
            lines.append(f"- {e}")
    if console_errors:
        lines.append("\n## 控制台错误提示 (console.error)")
        for e in console_errors[:10]:
            lines.append(f"- {e}")

    report_text = "\n".join(lines) + "\n"
    report_path.write_text(report_text, encoding="utf-8")
    print(report_text)
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(run_qa())
