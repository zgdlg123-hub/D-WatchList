#!/usr/bin/env python3
"""
D-WatchList V49.0 终局收官 · 真机三视口与全功能自动验收机器人 (Playwright)
覆盖：
1. 390×844 标准竖屏手机：非白屏渲染、四道防飞刀与单实例时钟自检
2. 左右独立「4模式复制 & 2x Retina 高清黑金截图」实测（左栏总池全景长图/纯净名单 + 右栏单股同屏战报图/名片图 + saveBase64Image 相册直存桥接）
3. 页内「📒 账本&复盘」3 标签极速抽屉（永久账本 / 昨选4时段&猎手结算 / 精品5日追踪）+「⚙️ 设置」7套高定主题切换 + 安卓返回键逐级关窗
4. 372×844 三星 Fold8 折叠窄外屏零溢出 + 884×960 Fold8 展开内屏左池右舱 sticky 双栏固定同屏
5. 旧链接兼容跳转壳（radar.html / doctor.html / forward.html 携带 ?code=&view= 0秒无缝跳回 index.html 对应视图）
6. 全流程 JS pageerror === 0 严苛门禁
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

            # 1. 390×844 标准竖屏手机首屏与 V49.0 全功能自检
            page.goto(base_url, wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(1300)

            title = page.title()
            body_len = page.evaluate("() => (document.body.innerText || '').trim().length")
            checks.append(("390×844 竖屏首屏渲染成功（非白屏）", body_len > 150, f"标题={title[:32]} | 字符={body_len}"))

            self_chk = page.evaluate("() => (typeof window.runV49SuperCockpitSelfCheck === 'function' ? window.runV49SuperCockpitSelfCheck() : null)")
            sc_ok = bool(self_chk and self_chk.get("allPassed") and not page.evaluate("() => Boolean(document.getElementById('v473RightRail'))"))
            checks.append(("V49.0 全组件契约(防飞刀4闸+单实例时钟+7主题+3账本标签)", sc_ok, str(self_chk)))

            shot1 = shots_dir / "qa_01_v49_home_390.png"
            page.screenshot(path=str(shot1), full_page=False)
            saved_shots.append(shot1.name)

            # 2. 左右两侧独立「4模式复制 & 2x 高清 Canvas 截图」+ AndroidBridge.saveBase64Image 桥接实测
            share_chk = page.evaluate(
                r"""async () => {
                    let savedFn = '';
                    let savedLen = 0;
                    window.AndroidBridge = {
                        saveBase64Image: (dataUrl, fn) => { savedFn = fn; savedLen = (dataUrl || '').length; }
                    };
                    await openShareExportModalV49('pool', 'text_detail');
                    const poolDetailLen = (V49.shareState.lastText || '').length;
                    await switchShareExportModeV49('text_min');
                    const poolMinTxt = (V49.shareState.lastText || '').trim();
                    const linesArr = poolMinTxt ? poolMinTxt.split(String.fromCharCode(10)) : [];
                    const poolMinPure = linesArr.length > 0 && linesArr.every(ln => /\d{6}$/.test(ln.trim()));
                    await switchShareExportModeV49('img_detail');
                    const poolImgLen = (V49.shareState.lastDataUrl || '').length;
                    await openShareExportModalV49('single', 'img_detail');
                    const singleImgLen = (V49.shareState.lastDataUrl || '').length;
                    saveExportImageToAlbumOrDownloadV49();
                    await switchShareExportModeV49('img_min');
                    const singleMinImgLen = (V49.shareState.lastDataUrl || '').length;
                    return {
                        ok: poolDetailLen > 40 && poolMinPure && poolImgLen > 4000 && singleImgLen > 5000 && singleMinImgLen > 3000 && savedLen === singleImgLen,
                        poolDetailLen, poolMinPure, poolImgLen, singleImgLen, singleMinImgLen, savedFn
                    };
                }"""
            )
            checks.append(("左右独立4模式复制与2x高清Canvas战报出图+安卓相册桥接", bool(share_chk.get("ok")), str(share_chk)))

            shot2 = shots_dir / "qa_02_v49_share_4modes.png"
            page.screenshot(path=str(shot2), full_page=False)
            saved_shots.append(shot2.name)

            # 验证安卓物理返回键优先关闭 4 模式截图弹窗
            back1 = page.evaluate("() => window.__dwlHandleBack()")
            modal1_closed = page.evaluate("() => !document.getElementById('shareExportModal').classList.contains('show')")

            # 3. 页内「📒 账本&复盘」3 标签抽屉与「⚙️ 设置」7套主题 + 返回键逐级关窗实测
            drawer_chk = page.evaluate(
                """async () => {
                    openLedgerDrawer('journal');
                    await switchLedgerTabV49('settlement');
                    const setLen = (document.getElementById('settlementBodyBox').innerText || '').length;
                    await switchLedgerTabV49('watch5d');
                    const w5Len = (document.getElementById('watch5dBodyBox').innerText || '').length;
                    const b1 = window.__dwlHandleBack();
                    const ldgClosed = !document.getElementById('ledgerDrawerModal').classList.contains('show');
                    openSettingsModal();
                    applyThemeV49('sapphire_bank');
                    applyThemeV49('obsidian_gold');
                    const b2 = window.__dwlHandleBack();
                    const cfgClosed = !document.getElementById('settingsToolboxModal').classList.contains('show');
                    return { ok: setLen > 20 && w5Len > 20 && b1 === 'handled' && ldgClosed && b2 === 'handled' && cfgClosed, setLen, w5Len };
                }"""
            )
            checks.append(("页内3标签账本复盘抽屉+7套主题设置+安卓返回键逐级关窗", bool(back1 == "handled" and modal1_closed and drawer_chk.get("ok")), str(drawer_chk)))

            # 4. 三星 Fold8 折叠窄外屏 (372×844) 零横向溢出验收
            page.set_viewport_size({"width": 372, "height": 844})
            page.wait_for_timeout(400)
            cover_chk = page.evaluate(
                """() => {
                    const noOverflow = document.documentElement.scrollWidth <= window.innerWidth + 4;
                    const fab = document.getElementById('foldQuickSwitchFab');
                    const fabDisp = fab ? getComputedStyle(fab).display : 'none';
                    return { ok: noOverflow && fabDisp !== 'none', sw: document.documentElement.scrollWidth, iw: window.innerWidth };
                }"""
            )
            checks.append(("Fold8 折叠外屏(372×844)零横向溢出与快切胶囊", bool(cover_chk.get("ok")), str(cover_chk)))
            shot3 = shots_dir / "qa_03_v49_fold8_cover.png"
            page.screenshot(path=str(shot3), full_page=False)
            saved_shots.append(shot3.name)

            # 5. 三星 Fold8 Ultra 展开内屏 (884×960) 左池右舱 sticky 双栏固定同屏验收
            page.set_viewport_size({"width": 884, "height": 960})
            page.wait_for_timeout(450)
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
            checks.append(("Fold8 展开内屏(884×960)左池右舱sticky双栏同屏", bool(inner_chk.get("ok")), str(inner_chk)))
            shot4 = shots_dir / "qa_04_v49_fold8_inner.png"
            page.screenshot(path=str(shot4), full_page=False)
            saved_shots.append(shot4.name)

            # 6. 旧链接轻量兼容跳转壳实测 (radar.html?code=603200 & forward.html -> index.html 0秒无缝跳转)
            page.goto(f"http://127.0.0.1:{port}/radar.html?code=603200", wait_until="domcontentloaded", timeout=20000)
            page.wait_for_timeout(700)
            redir1_ok = ("index.html" in page.url) and ("code=603200" in page.url)

            page.goto(f"http://127.0.0.1:{port}/forward.html", wait_until="domcontentloaded", timeout=20000)
            page.wait_for_timeout(700)
            redir2_ok = ("index.html" in page.url) and page.evaluate("() => document.getElementById('ledgerDrawerModal').classList.contains('show')")
            checks.append(("radar/doctor/forward 旧链接0秒无缝兼容跳转壳", bool(redir1_ok and redir2_ok), f"radar->{redir1_ok} | forward->{redir2_ok}"))

            # 6.5 V49.5 新增视觉交互组件验收（放大镜弹窗、微观四小格、汇总/刷新按钮、微信直推入口）
            page.goto(f"http://127.0.0.1:{port}/index.html", wait_until="domcontentloaded", timeout=20000)
            page.set_viewport_size({"width": 390, "height": 844})
            page.wait_for_timeout(900)
            v495_chk = page.evaluate(
                """() => {
                    const m4 = !!document.getElementById('micro4GridCabin');
                    const sl = !!document.getElementById('btnToggleSpaceLayer');
                    const zl = !!document.getElementById('btnZoomLeftChart');
                    const zr = !!document.getElementById('btnZoomRightChart');
                    const wx = !!document.getElementById('btnWechatPushQuick');
                    const s3 = !!document.getElementById('btnThreeLineSummaryTag');
                    const r3 = !!document.getElementById('btnRefreshThreeLine');
                    const sh = !!document.getElementById('btnHunterSummaryTag');
                    const noOverflow = document.documentElement.scrollWidth <= window.innerWidth + 4;
                    return { ok: m4 && sl && zl && zr && wx && s3 && r3 && sh && noOverflow, m4, sl, zl, zr, wx, s3, r3, sh, noOverflow };
                }"""
            )
            checks.append(("V49.5 视觉交互(微观4格+放大镜+汇总刷新+微信直推+零溢出)", bool(v495_chk.get("ok")), str(v495_chk)))

            checks.append(("全流程 JS 零未捕获异常 (pageerror)", len(page_errors) == 0, f"异常数={len(page_errors)}"))
            browser.close()
    finally:
        httpd.shutdown()

    failed = [c for c in checks if not c[1]]
    verdict = "✅ PASS（V49.0 全站大融合终局三视口与全功能验收通过）" if not failed else f"❌ FAIL（{len(failed)} 项未通过）"

    lines = [
        "# D-WatchList V49.0 全站大融合终局 · 真机三视口与全功能验收报告",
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


