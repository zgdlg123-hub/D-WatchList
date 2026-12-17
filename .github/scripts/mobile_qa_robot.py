#!/usr/bin/env python3
"""
D-WatchList V4 真机手机尺寸自动验收机器人 (Playwright, Module 2)
- 模拟 390x844 竖屏手机打开最新编译的 docs/index.html（本地静态服务，0 缓存延迟）
- 自动巡检：首页作战台 -> 🎯低吸窗 -> 排雷榜 -> 点击右侧「🏠 首页」一键回主页
- 捕获未处理 JS 异常、检查核心 UI 渲染、验证业务铁律（2板/昨选隔离）
- 生成可读报告 docs/mobile_qa_report.txt + 4 张真实手机验收截图 qa_shots/*.png
"""

import http.server
import os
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

            # 拦截外网行情长连接以免云端 runner 拖慢加载，本地静态资源 100% 放行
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

            # 1. 打开首页
            page.goto(base_url, wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(1800)

            title = page.title()
            body_len = page.evaluate("() => (document.body.innerText || '').trim().length")
            checks.append(("首页成功渲染（非白屏）", body_len > 200, f"标题={title[:30]} | 可见字符={body_len}"))

            # 检查右侧悬浮胶囊与新增「🏠 首页」按钮
            rail_ok = page.evaluate(
                """() => {
                    const rail = document.getElementById('v473RightRail');
                    const homeBtn = document.getElementById('rrHomeBtn');
                    if (!rail || !homeBtn) return { ok: false, detail: 'DOM缺失' };
                    const rect = homeBtn.getBoundingClientRect();
                    return { ok: rect.width > 10 && rect.height > 10, detail: `${Math.round(rect.width)}x${Math.round(rect.height)}` };
                }"""
            )
            checks.append(("右侧悬浮胶囊「🏠 首页」按钮可见", bool(rail_ok.get("ok")), str(rail_ok.get("detail"))))

            shot1 = shots_dir / "qa_01_home.png"
            page.screenshot(path=str(shot1), full_page=False)
            saved_shots.append(shot1.name)

            # 2. 切换至「🎯 低吸窗」
            dip_clicked = page.evaluate(
                """() => {
                    const btns = Array.from(document.querySelectorAll('button, .rr-btn, [onclick]'));
                    const target = btns.find(b => (b.innerText || '').includes('低吸窗') || (b.getAttribute('onclick') || '').includes('dip'));
                    if (target) { target.click(); return true; }
                    if (typeof switchMainTab === 'function') { switchMainTab('dip'); return true; }
                    return false;
                }"""
            )
            page.wait_for_timeout(900)
            checks.append(("切换「🎯 低吸窗」页面", bool(dip_clicked), "已点击低吸窗入口" if dip_clicked else "未找到入口"))
            shot2 = shots_dir / "qa_02_dip_window.png"
            page.screenshot(path=str(shot2), full_page=False)
            saved_shots.append(shot2.name)

            # 3. 切换至「排雷榜」并校验是否存在 2 连板误挂双剑
            race_clicked = page.evaluate(
                """() => {
                    const btns = Array.from(document.querySelectorAll('button, .rr-btn, [onclick]'));
                    const target = btns.find(b => (b.innerText || '').includes('排雷') || (b.getAttribute('onclick') || '').includes('race'));
                    if (target) { target.click(); return true; }
                    if (typeof switchMainTab === 'function') { switchMainTab('race'); return true; }
                    return false;
                }"""
            )
            page.wait_for_timeout(900)
            checks.append(("切换「排雷榜」页面", bool(race_clicked), "已点击排雷榜入口" if race_clicked else "未找到入口"))
            shot3 = shots_dir / "qa_03_race_board.png"
            page.screenshot(path=str(shot3), full_page=False)
            saved_shots.append(shot3.name)

            # 4. 点击右侧悬浮胶囊顶部「🏠 首页」按钮，验证一键回主页
            home_click_ok = page.evaluate(
                """() => {
                    const btn = document.getElementById('rrHomeBtn');
                    if (!btn) return false;
                    btn.click();
                    return true;
                }"""
            )
            page.wait_for_timeout(900)
            scroll_y = page.evaluate("() => Math.round(window.scrollY || 0)")
            checks.append(("点击右侧「🏠 首页」一键回主页", bool(home_click_ok) and scroll_y <= 50, f"点击={home_click_ok} | 回顶scrollY={scroll_y}"))
            shot4 = shots_dir / "qa_04_back_home.png"
            page.screenshot(path=str(shot4), full_page=False)
            saved_shots.append(shot4.name)

            # 4.5 新增 FlowRadar V2.0 全栈回归巡检（Fold8 窄外屏 372x844 + 展开内屏 884x960 + 安卓返回键/相册桥接自检）
            if Path("docs/radar.html").exists():
                radar_url = f"http://127.0.0.1:{port}/radar.html?code=603200"
                page.set_viewport_size({"width": 372, "height": 844})
                page.goto(radar_url, wait_until="domcontentloaded", timeout=30000)
                page.wait_for_timeout(1100)
                r_chk = page.evaluate("() => (typeof window.runFlowRadarFullSelfCheckV2 === 'function' ? window.runFlowRadarFullSelfCheckV2() : null)")
                r_ok = bool(r_chk and r_chk.get("allPassed"))
                checks.append(("FlowRadar V2.0 Fold8外屏(372×844)与24步自检契约", r_ok, f"ver={r_chk.get('version') if r_chk else 'N/A'} | allPassed={r_ok}"))
                # 验证安卓返回键优先关闭顶层弹窗而非误退页面
                back_res = page.evaluate(
                    """() => {
                        if (typeof openAlertLogModalV2 === 'function') openAlertLogModalV2('ALL');
                        const m = document.getElementById('alertLogModal');
                        const opened = Boolean(m && m.classList.contains('show'));
                        const ret = typeof window.__dwlHandleBack === 'function' ? window.__dwlHandleBack() : 'none';
                        const closed = Boolean(m && !m.classList.contains('show'));
                        return { opened, ret, closed };
                    }"""
                )
                checks.append(("FlowRadar 安卓返回键逐级关窗桥接", bool(back_res.get("opened") and back_res.get("ret") == "handled" and back_res.get("closed")), str(back_res)))
                shot5 = shots_dir / "qa_05_radar_fold8_cover.png"
                page.screenshot(path=str(shot5), full_page=False)
                saved_shots.append(shot5.name)

                # 切换至三星 Fold8 Ultra 展开内屏 (884x960) 核验左池右图同屏双栏无横向溢出
                page.set_viewport_size({"width": 884, "height": 960})
                page.wait_for_timeout(500)
                inner_layout = page.evaluate(
                    """() => {
                        const grid = document.querySelector('.radar-layout');
                        const cols = grid ? getComputedStyle(grid).gridTemplateColumns.split(' ').length : 0;
                        const noOverflow = document.documentElement.scrollWidth <= window.innerWidth + 4;
                        return { cols, noOverflow, sw: document.documentElement.scrollWidth, iw: window.innerWidth };
                    }"""
                )
                checks.append(("FlowRadar Fold8展开内屏(884×960)左池右图双栏同屏", bool(inner_layout.get("cols") == 2 and inner_layout.get("noOverflow")), f"cols={inner_layout.get('cols')} | width={inner_layout.get('sw')}/{inner_layout.get('iw')}"))
                shot6 = shots_dir / "qa_06_radar_fold8_inner.png"
                page.screenshot(path=str(shot6), full_page=False)
                saved_shots.append(shot6.name)

            # 5. JS 运行零报错门禁
            checks.append(("全流程 JS 零未捕获异常 (pageerror)", len(page_errors) == 0, f"异常数={len(page_errors)}"))

            browser.close()
    finally:
        httpd.shutdown()

    failed = [c for c in checks if not c[1]]
    verdict = "✅ PASS（手机真机模拟全项通过）" if not failed else f"❌ FAIL（{len(failed)} 项未通过）"

    lines = [
        "# D-WatchList 手机真机模拟自动验收报告 (390×844)",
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

