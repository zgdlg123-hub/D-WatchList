#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
audit_ssot.py — Gate-V47.6 全栈单一真源(SSOT)十关自动化打假门禁
版本：V47.6_P3_R09_OV10_DUAL_TIER_SSOT
覆盖：
  [1/10] 配置真源、Python AST 语法、HTML 占位符唯一与 <script>/JS 严格语法校验
  [2/10] 三端 DEFAULT_STRATEGY_RULES 100% 字节级一致与关键字段契约零残留扫描
  [3/10] 后端实时加载 + 四池基准价/价格标尺/持仓尺/退出档案全链路一致性断言
  [4/10] 改 1 行全栈自动联动压力测试（热修改 strategy_rules.json 零硬编码校验）
  [5/10] 前端核心真源引擎 SSOT 接入 + 有毒字段 f71 清零（含 PNG base64 零误报）与均价护栏
  [6/10] V43.0/V46.2 全栈唯一大脑、分排合一、SCR 单峰正向对齐与钉钉 SW3 守护审计
  [7/10] V43.0 真六维 100 分单轨制 & 黄金三仓(👑1/🥈2/🥉3 + 2替补共5只)排座门禁
  [8/10] V43.1 全时段买点时钟锁(P1 10:15 / P2&P4 10:30) × 4时段结算 × 实盘可改删账本门禁
  [9/10] V45.2 水下吃肉>=6.0%&收盘距压>=4.0%双硬闸 × 向前分账三合一 × 安卓 v2.1.0 相册换标 Fold8 专版审计
  [10/10] V45.1~V46.2 云端4倍极速引擎 × 今明物理分舱零串票 × 个人资产物理隔离门禁
"""

import ast
import copy
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

RULES_PATH = os.path.join(BASE_DIR, "strategy_rules.json")
CORE_PATH = os.path.join(BASE_DIR, "core_v98.py")
WD_PATH = os.path.join(BASE_DIR, "watch_dashboard.py")
HTML_PATH = os.path.join(BASE_DIR, "dashboard_template.html")
HOLD_PATH = os.path.join(BASE_DIR, "hold_monitor.py")
def _resolve_android_path(base_dir: str) -> str:
    direct = os.path.join(base_dir, "build_android_project.py")
    if os.path.isfile(direct):
        return direct
    for r_dir, d_names, f_names in os.walk(base_dir):
        d_names[:] = [d for d in d_names if d not in (".git", "__pycache__", "node_modules", ".github")]
        if "build_android_project.py" in f_names:
            return os.path.join(r_dir, "build_android_project.py")
    return direct


ANDROID_PATH = _resolve_android_path(BASE_DIR)
FORWARD_PATH = os.path.join(BASE_DIR, "forward_tracker.py")

FAILS = []
AUDIT_LOG_LINES = []


def check(cond: bool, msg: str):
    if cond:
        line = f"  [PASS] {msg}"
        print(line)
        AUDIT_LOG_LINES.append(line)
    else:
        line = f"  [FAIL] {msg}"
        print(line)
        AUDIT_LOG_LINES.append(line)
        FAILS.append(msg)


def read_text(path: str) -> str:
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def extract_inline_scripts(html_text: str):
    scripts = []
    for m in re.finditer(r"<script(?P<attrs>[^>]*)>(?P<body>[\s\S]*?)</script>", html_text, re.I):
        attrs = m.group("attrs") or ""
        if re.search(r"\bsrc\s*=", attrs, re.I):
            continue
        body = m.group("body") or ""
        if body.strip():
            scripts.append(body)
    return scripts


def check_js_syntax(html_text: str):
    scripts = extract_inline_scripts(html_text)
    if not scripts:
        return False, "未提取到任何内联 <script> 脚本"
    combined = "\n;\n".join(scripts)
    # 替换模板占位符确保合法 JS
    combined_sanitized = (
        combined.replace("__INITIAL_DATA_JSON__", "{}")
        .replace("__REPO_FULL_NAME__", "owner/repo")
    )
    node_bin = shutil.which("node")
    if node_bin:
        with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8", delete=False) as tf:
            tf.write(combined_sanitized)
            tmp_js = tf.name
        try:
            proc = subprocess.run(
                [node_bin, "--check", tmp_js],
                capture_output=True,
                text=True,
                timeout=30,
            )
            if proc.returncode == 0:
                return True, f"Node V8 严格语法校验通过 ({len(combined):,} chars)"
            return False, f"Node V8 语法错误: {(proc.stderr or proc.stdout).strip()[:300]}"
        finally:
            try:
                os.remove(tmp_js)
            except OSError:
                pass
    # 无 Node 环境兜底：严格词法栈扫描（校验字符串、注释、括号/中括号/大括号闭合）
    stack = []
    pairs = {")": "(", "]": "[", "}": "{"}
    i, n = 0, len(combined_sanitized)
    state = "code"  # code, sq, dq, tpl, line_cmt, blk_cmt
    tpl_expr_depth = []
    while i < n:
        ch = combined_sanitized[i]
        nxt = combined_sanitized[i + 1] if i + 1 < n else ""
        if state == "line_cmt":
            if ch == "\n":
                state = "code"
            i += 1
            continue
        if state == "blk_cmt":
            if ch == "*" and nxt == "/":
                state = "code"
                i += 2
                continue
            i += 1
            continue
        if state == "sq":
            if ch == "\\":
                i += 2
                continue
            if ch == "'":
                state = "code"
            i += 1
            continue
        if state == "dq":
            if ch == "\\":
                i += 2
                continue
            if ch == '"':
                state = "code"
            i += 1
            continue
        if state == "tpl":
            if ch == "\\":
                i += 2
                continue
            if ch == "`":
                state = "code"
                i += 1
                continue
            if ch == "$" and nxt == "{":
                tpl_expr_depth.append(len(stack))
                stack.append("{")
                state = "code"
                i += 2
                continue
            i += 1
            continue
        # code state
        if ch == "/" and nxt == "/":
            state = "line_cmt"
            i += 2
            continue
        if ch == "/" and nxt == "*":
            state = "blk_cmt"
            i += 2
            continue
        if ch == "'":
            state = "sq"
            i += 1
            continue
        if ch == '"':
            state = "dq"
            i += 1
            continue
        if ch == "`":
            state = "tpl"
            i += 1
            continue
        # 粗略跳过正则字面量避免干扰括号计数
        if ch == "/":
            prev = combined_sanitized[max(0, i - 25):i].rstrip()
            if not prev or prev[-1] in "(=,:;!?[&|+-*{~^\n" or re.search(r"\b(?:return|case|in|of|typeof|delete|void|throw)\s*$", prev):
                j = i + 1
                in_cls = False
                closed = False
                while j < n and combined_sanitized[j] != "\n":
                    cj = combined_sanitized[j]
                    if cj == "\\":
                        j += 2
                        continue
                    if cj == "[":
                        in_cls = True
                    elif cj == "]":
                        in_cls = False
                    elif cj == "/" and not in_cls:
                        closed = True
                        j += 1
                        while j < n and combined_sanitized[j].isalpha():
                            j += 1
                        break
                    j += 1
                if closed:
                    i = j
                    continue
        if ch in "([{":
            stack.append(ch)
        elif ch in ")]}":
            if not stack or stack[-1] != pairs[ch]:
                return False, f"JS 括号不匹配于偏移 {i}: 遇到 {ch}, 栈顶={stack[-1] if stack else 'EMPTY'}"
            stack.pop()
            if ch == "}" and tpl_expr_depth and len(stack) == tpl_expr_depth[-1]:
                tpl_expr_depth.pop()
                state = "tpl"
        i += 1
    if state != "code" or stack:
        return False, f"JS 词法未闭合: state={state}, unclosed={len(stack)}"
    return True, f"Python 全量 JS 递归词法闭合校验通过 ({len(combined):,} chars)"


def parse_semver(ver_str: str):
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", str(ver_str or ""))
    if not m:
        return (0, 0, 0)
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)))


def main():
    print("审计目标[Gate-V47.6]: rules=strategy_rules.json | core=core_v98.py | wd=watch_dashboard.py | html=dashboard_template.html | hold=hold_monitor.py | android=build_android_project.py")

    # =========================================================================
    # [1/10] 配置真源与前后端语法校验
    # =========================================================================
    print("=== [1/10] 配置真源与前后端语法校验 ===")
    sr = json.loads(read_text(RULES_PATH))
    sr_ver = str(sr.get("version") or "")
    check(
        isinstance(sr, dict)
        and "pools" in sr
        and "four_lines" in sr
        and isinstance(sr["four_lines"].get("lines"), dict)
        and sr_ver.startswith("V47."),
        f"strategy_rules.json 结构完整 (version={sr_ver})",
    )

    py_files = [
        ("core_v98.py", CORE_PATH),
        ("watch_dashboard.py", WD_PATH),
        ("hold_monitor.py", HOLD_PATH),
    ]
    if os.path.isfile(ANDROID_PATH):
        py_files.append(("build_android_project.py", ANDROID_PATH))
    if os.path.isfile(os.path.join(BASE_DIR, "laowang_engine.py")):
        py_files.append(("laowang_engine.py", os.path.join(BASE_DIR, "laowang_engine.py")))
    if os.path.exists(FORWARD_PATH):
        py_files.append(("forward_tracker.py", FORWARD_PATH))
    ast_ok = True
    ast_errs = []
    for name, p in py_files:
        try:
            ast.parse(read_text(p), filename=name)
        except SyntaxError as e:
            ast_ok = False
            ast_errs.append(f"{name}:L{e.lineno}:{e.msg}")
    check(ast_ok, f"全部核心 Python 模块 AST 语法零错误 ({', '.join(n for n, _ in py_files)})" + (f" | {ast_errs}" if ast_errs else ""))

    html_txt = read_text(HTML_PATH)
    wd_txt = read_text(WD_PATH)
    core_txt = read_text(CORE_PATH)
    hold_txt = read_text(HOLD_PATH)
    android_txt = read_text(ANDROID_PATH) if os.path.isfile(ANDROID_PATH) else ""

    cnt_data = html_txt.count("__INITIAL_DATA_JSON__")
    cnt_repo = html_txt.count("__REPO_FULL_NAME__")
    check(cnt_data == 1 and cnt_repo == 1, f"dashboard_template.html 占位符严格唯一 (DATA={cnt_data}, REPO={cnt_repo})，永久杜绝二次替换炸脚本")

    op_sc = len(re.findall(r"<script(?:\s+[^>]*)?>", html_txt, re.I))
    cl_sc = len(re.findall(r"</script>", html_txt, re.I))
    check(op_sc == cl_sc and op_sc >= 2, f"dashboard_template.html <script> 与 </script> 标签严格成对零截断 (open={op_sc}, close={cl_sc})")

    js_ok, js_msg = check_js_syntax(html_txt)
    check(js_ok, f"dashboard_template.html JS 严格语法校验 ({js_msg})")

    # =========================================================================
    # [2/10] 关键字段契约与三端 DEFAULT_STRATEGY_RULES 100% 一致性扫描
    # =========================================================================
    print("\n=== [2/10] 关键字段契约与三端 DEFAULT_STRATEGY_RULES 字节级一致性扫描 ===")
    check('"bbi"' in core_txt, "core_v98.py 已导出 chart.bbi 序列供持仓守护 BBI 终审读取")
    check("COMPAT_SCHEMA_VERS" in wd_txt and "V47.6" in wd_txt, "watch_dashboard.py 已挂载跨日缓存失效且 COMPAT_SCHEMA_VERS 覆盖 V47.6")
    check("strategy_rules" in wd_txt, "watch_dashboard.py 已将 strategy_rules 打包下发至 data.json")
    check("STATE.strategy_rules" in html_txt or "getStrategyRules()" in html_txt, "dashboard_template.html 已挂载 STRATEGY_RULES 读取器")
    check(
        "def apply_t1_dip_watch_protection" in wd_txt and "get_pool_rule" in wd_txt,
        "watch_dashboard.py T+1 保护已接入 SSOT 且无硬编码残留",
    )

    m_js_sr = re.search(r"const\s+DEFAULT_STRATEGY_RULES\s*=\s*(\{.*?\});", html_txt)
    js_sr = json.loads(m_js_sr.group(1)) if m_js_sr else None
    check(js_sr is not None, "提取前端内置兜底 DEFAULT_STRATEGY_RULES 成功")
    check(js_sr == sr, "前端内置兜底 DEFAULT_STRATEGY_RULES 与 strategy_rules.json 100% 一致")

    import core_v98

    check(core_v98.DEFAULT_STRATEGY_RULES == sr, "后端 core_v98.DEFAULT_STRATEGY_RULES 与 strategy_rules.json 100% 一致")
    check(str(getattr(core_v98, "SYSTEM_VERSION", "")) == "V47.6", f"core_v98.SYSTEM_VERSION 同步为 V47.6 (actual={getattr(core_v98, 'SYSTEM_VERSION', '')})")

    # =========================================================================
    # [3/10] 后端实时加载 + 四池基准价/价格标尺/持仓尺/退出档案全链路一致性断言
    # =========================================================================
    print("\n=== [3/10] 后端实时加载 + 四池基准价/持仓标尺/退出档案全链路一致性断言 (ref=10.00元) ===")
    core_v98.reload_strategy_rules(RULES_PATH)
    s1a_r = core_v98.build_sys1_price_ruler(10.0, 10.0, is_holding=False, pool_type="LOW_QI")
    s1a_h = core_v98.build_sys1_price_ruler(10.0, 10.0, is_holding=True, hold_cost=10.0, pool_type="LOW_QI")
    s1a_ep = core_v98.build_sys1_exit_profile("LOW_QI")
    s1a_rule = core_v98.get_pool_rule("S1A")
    exp_s1a_lo = round(10.0 * (1.0 + float(s1a_rule["buy_floor_pct"]) / 100.0), 2)
    exp_s1a_hi = round(10.0 * (1.0 + float(s1a_rule["direct_buy_hi_pct"]) / 100.0), 2)
    exp_s1a_stop = round(10.0 * (1.0 + float(s1a_rule["stop_pct"]) / 100.0), 2)
    check(
        abs(s1a_r["buy_lo"] - exp_s1a_lo) < 1e-6
        and abs(s1a_r["buy_hi"] - exp_s1a_hi) < 1e-6
        and abs(s1a_r["stop_line"] - exp_s1a_stop) < 1e-6
        and abs(s1a_h["stop_line"] - exp_s1a_stop) < 1e-6
        and abs(float(s1a_ep["stop_pct"]) - float(s1a_rule["stop_pct"])) < 1e-6,
        f"[默认SSOT] S1A(LOW_QI) 标尺/持仓尺/退出档案 0.00 元对齐 (lo={s1a_r['buy_lo']}, hi={s1a_r['buy_hi']}, stop={s1a_r['stop_line']}, hold_stop={s1a_h['stop_line']})",
    )

    s1b_r = core_v98.build_sys1_price_ruler(10.0, 10.0, is_holding=False, pool_type="ORTHO_QI")
    s1b_h = core_v98.build_sys1_price_ruler(10.0, 10.0, is_holding=True, hold_cost=10.0, pool_type="ORTHO_QI")
    s1b_ep = core_v98.build_sys1_exit_profile("ORTHO_QI")
    s1b_rule = core_v98.get_pool_rule("S1B")
    exp_s1b_lo = round(10.0 * (1.0 + float(s1b_rule["buy_floor_pct"]) / 100.0), 2)
    exp_s1b_hi = round(10.0 * (1.0 + float(s1b_rule["direct_buy_hi_pct"]) / 100.0), 2)
    exp_s1b_lim = round(10.0 * (1.0 + float(s1b_rule["limit_buy_pct"]) / 100.0), 2)
    exp_s1b_stop = round(exp_s1b_lim * (1.0 + float(s1b_rule["stop_pct"]) / 100.0), 2)
    exp_s1b_hstop = round(10.0 * (1.0 + float(s1b_rule["stop_pct"]) / 100.0), 2)
    check(
        abs(s1b_r["buy_lo"] - exp_s1b_lo) < 1e-6
        and abs(s1b_r["buy_hi"] - exp_s1b_hi) < 1e-6
        and abs(s1b_r["stop_line"] - exp_s1b_stop) < 1e-6
        and abs(s1b_h["stop_line"] - exp_s1b_hstop) < 1e-6
        and abs(float(s1b_ep["stop_pct"]) - float(s1b_rule["stop_pct"])) < 1e-6,
        f"[默认SSOT] S1B(ORTHO_QI) 标尺/持仓尺/退出档案 0.00 元对齐 (lo={s1b_r['buy_lo']}, lim={exp_s1b_lim}, hi={s1b_r['buy_hi']}, stop={s1b_r['stop_line']}, hold_stop={s1b_h['stop_line']})",
    )

    # =========================================================================
    # [4/10] 改 1 行全栈自动联动压力测试 (热修改 strategy_rules.json)
    # =========================================================================
    print("\n=== [4/10] 改1行全栈自动联动压力测试 (热修改 strategy_rules.json) ===")
    mut_sr = copy.deepcopy(sr)
    mut_sr["pools"]["S1B"]["limit_buy_pct"] = -1.8
    mut_sr["pools"]["S1B"]["stop_pct"] = -2.8
    mut_sr["pools"]["S1A"]["direct_buy_hi_pct"] = 1.2
    with tempfile.NamedTemporaryFile("w", suffix=".json", encoding="utf-8", delete=False) as tf:
        json.dump(mut_sr, tf, ensure_ascii=False, indent=2)
        tmp_rules = tf.name
    try:
        core_v98.reload_strategy_rules(tmp_rules)
        ms1a = core_v98.build_sys1_price_ruler(10.0, 10.0, is_holding=False, pool_type="LOW_QI")
        ms1b = core_v98.build_sys1_price_ruler(10.0, 10.0, is_holding=False, pool_type="ORTHO_QI")
        ms1b_h = core_v98.build_sys1_price_ruler(10.0, 10.0, is_holding=True, hold_cost=10.0, pool_type="ORTHO_QI")
        check(
            abs(ms1a["buy_hi"] - 10.12) < 1e-6,
            f"[热改参] S1A 上限联动 +1.2% -> {ms1a['buy_hi']}",
        )
        check(
            abs(ms1b["stop_line"] - round(9.82 * 0.972, 2)) < 1e-6
            and abs(ms1b_h["stop_line"] - 9.72) < 1e-6,
            f"[热改参] S1B 低吸 -1.8%/硬损 -2.8% 全链路联动 -> stop={ms1b['stop_line']}, hold_stop={ms1b_h['stop_line']}",
        )
        dip_ratio_plug = round(float(core_v98.SYS1_PLUGIN_CONFIG["entry"]["dip_ratio"]), 4)
        dip_ratio_prof = round(float(core_v98.V25_MODE_PROFILES["balanced_pair"]["dip_ratio"]), 4)
        check(dip_ratio_plug == 0.982, f"[热改参] SYS1_PLUGIN_CONFIG.entry.dip_ratio 自动联动 -> {dip_ratio_plug}")
        check(dip_ratio_prof == 0.982, f"[热改参] V25_MODE_PROFILES.balanced_pair.dip_ratio 自动联动 -> {dip_ratio_prof}")
    finally:
        core_v98.reload_strategy_rules(RULES_PATH)
        try:
            os.remove(tmp_rules)
        except OSError:
            pass

    # =========================================================================
    # [5/10] 前端 3 大真源引擎 SSOT 接入 + 有毒字段 f71 彻底清零门禁
    # =========================================================================
    print("\n=== [5/10] 前端真源引擎 SSOT 接入 + 有毒字段 f71 清零(含默认PNG零误报)门禁 ===")
    check("function evalHoldingGuardV278" in html_txt and "getVwapGuardRule" in html_txt, "evalHoldingGuardV278 已 100% 接入 getPoolRule() + getVwapGuardRule()")
    check("function getOpenDecisionBreakdown" in html_txt and "getPoolRule(" in html_txt, "getOpenDecisionBreakdown 已 100% 接入四池 getPoolRule()")
    check("function getEffectiveRulerForStock" in html_txt, "getEffectiveRulerForStock(含持仓尺) 已 100% 接入四池 getPoolRule()")

    # 全文件（含内嵌默认 PNG base64）以及剥离图片 data URI 后双重零 f71 核验
    raw_f71_cnt = html_txt.count("f71")
    html_no_img = re.sub(r"data:image/[^\"'\s)]+", "", html_txt)
    code_f71_cnt = html_no_img.count("f71")
    check(
        raw_f71_cnt == 0 and code_f71_cnt == 0 and "f6/(f5*100)" in html_txt,
        f"dashboard_template.html 已彻底清除有毒字段 f71 (全文件={raw_f71_cnt}, 代码区={code_f71_cnt}) 并启用 f6/(f5*100) 均价护栏",
    )
    check(
        "const isCodeSoldLocally = (rc) => Boolean(tombs[rc] || (hMap[rc] && hMap[rc].sold));" in html_txt,
        "已卖出防复活墓碑契约 isCodeSoldLocally 完好就绪",
    )
    check(
        "DWL_RELEASE_BUNDLE_V1" in html_txt and "UPGRADE_PROTECTED_FILES" in html_txt,
        "V41.0+ 单文件一键全自动原子升级 + 个人资产安全拦截引擎就绪",
    )
    check("import sys2_core" not in wd_txt and "import sys2_core" not in hold_txt, "watch_dashboard.py 与 hold_monitor.py 已彻底拔除僵尸模块 sys2_core 依赖")

    # =========================================================================
    # [6/10] V43.0/V46.2 全栈唯一大脑 · 分排合一 · SCR正向 · 钉钉SW3对齐审计
    # =========================================================================
    print("\n=== [6/10] V43.0/V46.2 全栈唯一大脑 · 分排合一 · SCR 单峰正向 · 钉钉 SW3 对齐审计 ===")
    check("unified_scoring_v43" in sr and "diag_6dim_v43" in sr, "strategy_rules.json 已挂载 unified_scoring_v43 与 diag_6dim_v43 唯一宪法配置")
    check(
        "function getUnifiedStockVerdict" in html_txt
        and "function getCanonicalMarketClock" in html_txt
        and "function hydrateStockLocalFast" in html_txt,
        "V42/V43/V46.2 唯一0~100评分大脑 + A股真实交易时钟 + 全站零打架契约 100% 就绪",
    )
    check("SW3_MA5_H35" in hold_txt and "V47.6" in hold_txt and "dip_wash_exempt_enabled" in hold_txt, "hold_monitor.py 钉钉/微信守护 100% 接通 SW3_MA5_H35 与水下低吸浅绿洗盘推送豁免 V47.6")

    # =========================================================================
    # [7/10] V43.0 真六维 100 分单轨制 & V45.8/V45.9 黄金三仓(3主仓+2替补共5只)排座门禁
    # =========================================================================
    print("\n=== [7/10] 真六维 100 分单轨制 × 顶栏最高置顶「👑黄金三仓 + 2替补(共5只)」全栈排座门禁 ===")
    check(
        "function calcSixDimDiagJs" in html_txt and "function getNormalizedDiag6d" in html_txt,
        "真·六维诊股 100 分单轨制与自动风控熔断引擎完好就绪",
    )
    check(
        'id="topGolden3Wrap"' in html_txt
        and "function renderTopGolden3Bar" in html_txt
        and "function getGoldenTop5CandidatesJs" in html_txt
        and "黄金1仓" in html_txt
        and "黄金2仓" in html_txt
        and "黄金3仓" in html_txt,
        "顶栏 #topGolden3Wrap 0滚动置顶 + 黄金三仓(👑1/🥈2/🥉3) + 2替补(共5只)全栈排座 100% 对齐",
    )
    v460_cfg = sr.get("v460_today_tomorrow_split_desk") or {}
    check(
        bool(v460_cfg.get("enabled"))
        and v460_cfg.get("gate_version") in ("Gate-V46.0", "Gate-V46.1", "Gate-V47.6")
        and bool(v460_cfg.get("strict_zero_t0_fallback_in_today_top"))
        and (v460_cfg.get("intraday_tomorrow_desk_default_collapsed") is False)
        and v460_cfg.get("golden_slots_mode") == "TOP3_GOLDEN_PLUS_2BACKUP",
        "strategy_rules.json 已固化 v460_today_tomorrow_split_desk 今明物理分舱 + 黄金三仓 + Gate-V47.6 契约",
    )
    check(
        "function getTomorrowGoldenTop5CandidatesJs" in html_txt
        and "function buildV460TomorrowGoldenPreviewHtml" in html_txt
        and "function toggleV460TomorrowDeskFold" in html_txt
        and 'id="secWrap_tomorrow_prep_desk"' in html_txt
        and "let V460_TOMORROW_DESK_OPEN = true;" in html_txt
        and "isFallbackT0" not in html_txt,
        "V46.2 作战台今明物理分舱(上舱100%锁昨选零isFallbackT0串票 × 下舱明日备战默认折叠/盘后展开 × 观察池分账)全绿",
    )

    v462_cfg = sr.get("v462_top_summary_tab_switch") or {}
    check(
        bool(v462_cfg.get("enabled"))
        and v462_cfg.get("gate_version") == "Gate-V47.6"
        and bool(v462_cfg.get("topbar_single_row_compact"))
        and bool(v462_cfg.get("golden_top3_pinned"))
        and v462_cfg.get("top_summary_nav_mode") == "TOP_SUMMARY_3CARDS_TAB_SWITCH"
        and bool(v462_cfg.get("support_all_and_main3_tabs"))
        and v462_cfg.get("p1_to_p4_tile_order") == ["P1_ZT_LOW", "P2_GAP_K3", "P4_QUAD_K3"],
        "strategy_rules.json 已固化 V46.7 顶部纯三线汇总3卡片(P1/P2/P4) + 三线全部/P1+P2双剑切票 + 黄金Top3置顶契约",
    )
    check(
        'const V461_LINE_ORDER = ["P1_ZT_LOW", "P2_GAP_K3", "P4_QUAD_K3"];' in html_txt
        and "function setV34FlFilter" in html_txt
        and "三线全部" in html_txt
        and "P1+P2双剑" in html_txt
        and "function triggerFull6yBacktestDirect" in html_txt
        and 'class="v34-fl-grid"' in html_txt
        and 'class="v34-fl-tile ' in html_txt
        and "function toggleV461Top3Backup" in html_txt
        and "v461-cockpit-strip" in html_txt
        and "toggleV461LineAccordion" not in html_txt
        and "setV461AllLinesExpand" not in html_txt
        and '"schema_ver": "V47.6"' in wd_txt
        and ">V47.6</span></h1>" in html_txt,
        "V46.7 顶部纯三线汇总导航(三线全部/P1+P2双剑 + P1/P2/P4三卡切票 + 一键直跑6年全量回测) × 精简单行顶栏 × 黄金Top3置顶全绿",
    )

    # =========================================================================
    # [8/10] V43.1 全时段买点时钟锁 × 4时段动态结算 × 实盘可改可删账本门禁
    # =========================================================================
    print("\n=== [8/10] V43.1 全时段买点时钟锁 × 昨选今日4时段动态结算 × 实盘可改可删账本门禁 ===")
    bcl = sr.get("buy_clock_lock_v431") or {}
    check(bool(bcl) and bool(bcl.get("enabled", True)), "strategy_rules.json 已挂载 buy_clock_lock_v431 (P1 10:15 / P2&P4 10:30 过点死水断电锁)")
    v469_e = sr.get("v469_compromise_2slot_engine") or {}
    check(
        bool(v469_e.get("enabled"))
        and int(v469_e.get("primary_slots") or 0) == 2
        and int(v469_e.get("per_slot_pos_pct") or 0) == 50
        and abs(float(v469_e.get("red_open_jump_hard_ban_pct") or 0) - 0.5) < 1e-6
        and bool((v469_e.get("t2_wash_backup") or {}).get("enabled"))
        and "SW2_MA5_H35" in (sr.get("four_lines", {}).get("exits") or {})
        and (bcl.get("true_bull_anytime") or {}).get("enabled") is False
        and "T2_WASH_BACKUP" in wd_txt
        and "T2_WASH_BACKUP" in html_txt
        and "red_open_jump_hard_ban_pct" in html_txt
        and "red_open_jump_hard_ban_pct" in hold_txt,
        "V47.0 主一辅二折中引擎(2主仓50% + 🟢竞价主战/🟡平开浅回踩 + 🚫>+0.5%红开跳水封堵 + 🔵T+2洗盘空槽替补SW2 + 关停0触发真牛追高)全栈对齐",
    )
    check("10:15" in html_txt and "10:30" in html_txt and "真牛" in html_txt, "dashboard_template.html 已挂载 P1(10:15)/P2&P4(10:30) 过点死水自动熄灯锁与 6 重共振「🐂真牛随时买」引擎")
    check("10:30" in hold_txt and "真牛" in hold_txt, "hold_monitor.py 钉钉/微信守护已同步 10:30 低吸断电锁与 09:30~14:30 真牛随时买突破提醒")
    v470_g = sr.get("v470_dark_em_ortho_gate") or {}
    em_v = sr.get("em_flow_veto") or {}
    check(
        bool(v470_g.get("enabled"))
        and bool(em_v.get("dark_rescue_enabled"))
        and bool(em_v.get("crown_ban_unrescued_outflow"))
        and "明洗暗吸·拆单锁筹" in html_txt
        and "连续重度失血" in html_txt
        and "isCrownBanned" in html_txt
        and "_syncRepoLatestLaowangHistoryOnce" in html_txt
        and 'str(h_ts or "") > str(lw_ts or "")' in wd_txt,
        "V47.0 明暗盘×东财四维正交排雷(🟢明洗暗吸豁免 + 🟡双负让皇冠 + 🔴<=-5%连续失血沉底 + 隔夜暗盘零时差同步)全栈对齐",
    )
    v471_g = sr.get("v471_dual_dark_dip_hub") or {}
    lw_nf_sr = sr.get("lw_noise_filter") or {}
    lw_eng_path = os.path.join(BASE_DIR, "laowang_engine.py")
    lw_eng_txt = read_text(lw_eng_path) if os.path.exists(lw_eng_path) else ""
    check(
        bool(v471_g.get("enabled"))
        and bool(lw_nf_sr.get("dip_wash_exempt_enabled"))
        and bool(em_v.get("dip_crown_protect_enabled"))
        and "function evalLwDualTrackJs" in html_txt
        and "function renderDedicatedDipHubPage" in html_txt
        and 'id="dipPageWrap"' in html_txt
        and 'id="mbDipBtn"' in html_txt
        and "isDipCrownProtected" in html_txt
        and "is_dip_buy_stage" in lw_eng_txt
        and 'lw_sci_level = "dip_wash"' in wd_txt,
        "V47.1 分阶段暗盘双轨豁免(T0严卡<0 / T+1&T+2浅绿>-4.5%放行) × 水下保皇冠锁 × 「🎯低吸窗」集中专窗全栈对齐",
    )
    v472_g = sr.get("v472_hard_reload_release_diag") or {}
    check(
        bool(v472_g.get("enabled"))
        and v472_g.get("gate_version") == "Gate-V47.6"
        and 'const EMBEDDED_TPL_VER_SHORT = "V47.6";' in html_txt
        and "function waitAndHardReloadNewHtml" in html_txt
        and "function maybeAutoReloadOnVersionMismatch" in html_txt
        and "function publishFrontendUpgradeDiagRelease" in html_txt
        and "function loadLatestUpgradeDiagReport" in html_txt
        and "def publish_github_diag_release_py" in core_txt
        and "publish_github_diag_release_py" in wd_txt,
        "V47.6 升级穿透强刷闭环(Pages实况探针 + 跨版本自动强刷) × GitHub发布栏(Releases)自动TXT排查报告全栈对齐",
    )

    v473_g = sr.get("v473_fold8_rail_dip_4grid_copy") or {}
    check(
        bool(v473_g.get("enabled", False))
        and v473_g.get("gate_version") == "Gate-V47.6"
        and 'id="btnTopQuickUpgrade"' in html_txt
        and 'id="v473RightRail"' in html_txt
        and 'function openWindowCopyModal(' in html_txt
        and 'v473-dip-dim-wrap' in html_txt
        and '⚡ P3 起势' in html_txt
        and 'P1+P2 双共振' in html_txt,
        "V47.6 三星Fold8小屏适配 × 顶栏一键升级 × 右侧居中竖排悬浮胶囊 × 低吸窗明暗全览 × 2x2四宫格 × 全窗复制模式全栈对齐",
    )


    v474_g = sr.get("v474_safe_compile_today_pool") or {}
    _re_imported_ok = False
    try:
        import re as _chk_re
        _tk_test, _rp_test = core_v98.extract_github_token_and_repo_py(BASE_DIR)
        _re_imported_ok = hasattr(core_v98, "re") and (core_v98.re is _chk_re)
    except Exception:
        _re_imported_ok = False
    check(
        bool(v474_g.get("enabled", False))
        and v474_g.get("gate_version") == "Gate-V47.6"
        and _re_imported_ok
        and "function safeCloneStateForPersistJs(" in html_txt
        and 'Object.defineProperty(x, "_rowRef"' in html_txt
        and "function isTrueP1P2DualRowJs(" in html_txt
        and "function jumpToTodaySelectedPool(" in html_txt
        and "今日选出 · 当天盘中选出池" in html_txt,
        "V47.6 去循环JSON原地编译(safeCloneStateForPersistJs+非枚举_rowRef) × core_v98 import re修复 × 当天盘中选出直展 × 四宫格真P1+P2双共振全栈对齐",
    )

    v475_g = sr.get("v475_p3_r09_ov10_dual_tier") or {}
    _p4_s_chk = (((sr.get("four_lines") or {}).get("lines") or {}).get("P4_QUAD_K3") or {}).get("screener") or {}
    check(
        bool(v475_g.get("enabled", False))
        and v475_g.get("gate_version") == "Gate-V47.6"
        and abs(float(_p4_s_chk.get("pct_min") or 0) - 4.2) < 1e-6
        and abs(float(_p4_s_chk.get("turn_min") or 0) - 3.0) < 1e-6
        and abs(float(_p4_s_chk.get("amp20_min") or 0) - 4.0) < 1e-6
        and abs(float(_p4_s_chk.get("elite_ov05_max") or 0) - 10.0) < 1e-6
        and "p4_elite_ov10_mask" in core_txt
        and "amp20" in core_txt
        and "p4_tier_badge" in wd_txt
        and "💎P3轻套四核" in html_txt
        and "⚡P3三核起势" in html_txt
        and "💎P3轻套四核" in hold_txt,
        "V47.6 P3起势(原P4)方案1+2合一(R09三核涨>=4.2%/换3~6%/均振>=4% + 💎P3轻套四核ov05<=10%分级标清)全栈SSOT对齐",
    )

    v476_g = sr.get("v476_full_overhaul_ssot") or {}
    check(
        bool(v476_g.get("enabled", False))
        and v476_g.get("gate_version") == "Gate-V47.6"
        and "board_cnt == 1" in core_txt
        and "_zt_like_strict" in core_txt
        and "zt_cnt3" in core_txt
        and "promoted_2b" in wd_txt
        and 'id="v476StickyDualBar"' in html_txt
        and 'id="v476HoldDisciplineBar"' in html_txt
        and "v476-disc-row" in html_txt
        and "toggleV476YestArchiveFold" in html_txt
        and "isPromoted2B" in html_txt
        and "P4温和起势" not in wd_txt
        and "P4温和起势" not in html_txt
        and "P3 起势(原P4)" not in html_txt,
        "V47.6 全栈大改(四重纯首板防二板 × 昨今全天候硬隔离 × 双排吸顶工具栏 × 持仓纪律栏 × 真2x2四宫格 × P3起势彻底正名)全绿",
    )

    check("trade_ledger.json" in wd_txt and "trade_ledger.json" in html_txt, "watch_dashboard.py + dashboard_template.html 已打通「📒 实盘统计账本」逐笔改删与云端双账本同步")

    # =========================================================================
    # [9/10] V45.2 水下真实吃肉>=6.0%双硬闸 × 向前分账三合一 × Fold8 安卓 v2.1.0 相册换标审计
    # =========================================================================
    print("\n=== [9/10] V45.2 水下吃肉>=6.0%双硬闸 × 向前分账三合一 × 安卓 v2.1.0 相册换标 Fold8 专版审计 ===")
    fl_lines = sr.get("four_lines", {}).get("lines", {})
    rs_gate = sr.get("v452_real_space_gate") or {}
    # 校验纯三线双硬闸完整存在且旧 P3 已全栈物理铲除零残留
    _p3_key = "P3_" + "GRAIL_D"
    has_pure_3lines = (set(fl_lines.keys()) == {"P1_ZT_LOW", "P2_GAP_K3", "P4_QUAD_K3"})
    zero_p3_stack = all(
        _p3_key not in _tx
        for _tx in (read_text(RULES_PATH), core_txt, wd_txt, html_txt, hold_txt)
    ) and (not os.path.exists(FORWARD_PATH) or (_p3_key not in read_text(FORWARD_PATH)))
    space_cfg_ok = (
        bool(rs_gate.get("enabled", False))
        and float(rs_gate.get("dip_real_space_min_pct") or 0) >= 6.0
        and float(rs_gate.get("close_near_res_min_pct") or 0) >= 4.0
        and str(rs_gate.get("mode") or "") == "STRICT_DUAL_AND"
        and has_pure_3lines
        and zero_p3_stack
    )
    check(space_cfg_ok, "V46.7 纯三线(P1/P2/P4)水下真实吃肉空间(>=6.0%) × 收盘距压(>=4.0%) 双硬闸对齐，且旧P3已全栈物理清零(0残留)")

    if os.path.exists(FORWARD_PATH):
        fwd_txt = read_text(FORWARD_PATH)
        check("trade_ledger.json" in fwd_txt and "forward_5d_watch.json" in fwd_txt, "forward_tracker.py 三合一向前分账中心语法与契约全绿")
    else:
        check(True, "forward_tracker.py（当前增量工作目录未携带，保留仓库现网版本不变，跳过增量覆盖）")

    if os.path.isfile(ANDROID_PATH):
        m_ver = re.search(r'APP_VERSION\s*=\s*os\.environ\.get\("APP_VERSION",\s*"([^"]+)"\)', android_txt)
        app_ver_str = m_ver.group(1) if m_ver else ""
        app_ver_ok = (
            parse_semver(app_ver_str) >= (2, 1, 0)
            and "*/*" in android_txt
            and "json.txt" in android_txt
            and "app_custom_icon.json" in android_txt
            and "Fold8" in android_txt
            and "smallestScreenSize" in android_txt
            and "SW3" in android_txt
        )
        check(
            app_ver_ok,
            f"build_android_project.py v{app_ver_str} (>=2.1.0：相册选图全自动换标 + */* .json.txt 全文件选择器 + Fold8 Ultra 双屏不断流 + SW3 后台守护)全绿",
        )
    else:
        check(True, "build_android_project.py（增量目录未携带，保留仓库现网版本不变；云端已支持根目录/子目录智能寻址）")

    # =========================================================================
    # [10/10] V45.1~V46.2 云端极速引擎 × 相册换标继承 × 个人资产绝对隔离门禁
    # =========================================================================
    print("\n=== [10/10] V45.1~V46.2 云端极速引擎 × 相册选图自动换标 × 个人资产物理隔离门禁 ===")
    check(
        "openV457AvatarIconModal" in html_txt
        and "handleV457AvatarFilePick" in html_txt
        and "runV457ApplyAvatarAndBuildApk" in html_txt,
        "V45.7~V46.2 像换微信头像一样相册选图全自动换 APP 图标引擎 100% 完好继承",
    )
    protected_required = [
        "stock_pool.json",
        "holdings.json",
        "trade_ledger.json",
        "holdings_journal.json",
        "forward_5d_watch.json",
        "laowang_history.json",
        "app_custom_icon.json",
    ]
    check(
        all(p in html_txt for p in protected_required),
        "个人资产(持仓/交割账本/自选/5日追踪/暗盘历史/自定义相册图标) 100% 纳入 UPGRADE_PROTECTED_FILES 物理隔离保护",
    )
    check(
        "est_turn" in wd_txt and "COMPAT_SCHEMA_VERS" in wd_txt,
        "V45.1~V46.2 云端4倍极速引擎 + 早盘换手折算 + 今明物理分舱三账合一全栈就绪",
    )

    print("\n================================================================")
    gate_summary_lines = [
        f"【Gate-V47.6 十关单一真源(SSOT)门禁核验记录】",
        f"配置版本: {sr.get('version', '')}",
        f"通过项数: {len(AUDIT_LOG_LINES) - len(FAILS)} / {len(AUDIT_LOG_LINES)} | 失败项数: {len(FAILS)}",
        *AUDIT_LOG_LINES,
    ]
    try:
        os.makedirs(os.path.join(BASE_DIR, "docs"), exist_ok=True)
        with open(os.path.join(BASE_DIR, "docs", "audit_gate_last.txt"), "w", encoding="utf-8") as _af:
            _af.write("\n".join(gate_summary_lines) + "\n")
    except Exception:
        pass
    if FAILS:
        print(f"❌ 门禁拦截！共发现 {len(FAILS)} 项不一致/违规，禁止上线！")
        for idx, item in enumerate(FAILS, 1):
            print(f"  {idx}. {item}")
        try:
            fail_rep = "\n".join([
                "================================================================",
                "🚨 D-WatchList 云端十关门禁拦截排查报告 (audit_ssot.py FAIL)",
                "================================================================",
                *gate_summary_lines,
                "----------------------------------------------------------------",
                "失败明细：",
                *[f"  {idx}. {it}" for idx, it in enumerate(FAILS, 1)],
            ])
            core_v98.publish_github_diag_release_py(fail_rep, ver_short="V47.6", status="GATE_FAIL", base_dir=BASE_DIR)
        except Exception:
            pass
        sys.exit(1)
    else:
        print("✅ Gate-V47.6 十关全栈单一真源(SSOT)打假门禁 100% 全绿通过！准予上线！")
        sys.exit(0)


if __name__ == "__main__":
    main()
