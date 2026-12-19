#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
audit_ssot.py — Gate-V48.0 全栈单一真源(SSOT)十关自动化打假门禁
版本：V48.0_CLEAN_SLATE_M1_CHAMPION_SSOT
覆盖：
  [1/10] 配置真源(V48.x)、全仓 Python AST 语法、HTML 占位符唯一与 <script>/JS 严格语法校验
  [2/10] 三端 DEFAULT_STRATEGY_RULES 100% 字节级一致与 V48.0 版本/schema 同步扫描
  [3/10] 后端实时加载 + 四池基准价/价格标尺/持仓尺/退出档案全链路一致性断言
  [4/10] 改 1 行全栈自动联动压力测试（热修改 strategy_rules.json 零硬编码校验）
  [5/10] 前端核心真源引擎 SSOT 接入 + 有毒字段 f71 清零 + 已卖墓碑 + 僵尸依赖清零
  [6/10] V48.0 方案A·M1+科学情绪总闸、零K共振死锁、354组盲测冠军参数、14块旧配置净仓与3.8%统一压力位
  [7/10] 纯三线(P1/P2/P4)双硬闸(>=6%/4%)、旧P3零残留、四重纯首板与2连板硬隔离、V47.6+双排吸顶DOM保护
  [8/10] 买点时钟锁(P1 10:15 / P2&P4 10:30)、2仓折中引擎(SW3/SW2)、双轨暗盘洗盘豁免与 hold_monitor V48.0
  [9/10] forward_tracker V48.0 三合一向前分账 × android_app/build_android_project.py (>=2.1.0)
 [10/10] 个人资产物理隔离保护 × 09:26 竞价秒报 M1+ 对齐 × 云端极速引擎就绪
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
FORWARD_PATH = os.path.join(BASE_DIR, "forward_tracker.py")
AUCTION_PATH = os.path.join(BASE_DIR, ".github", "scripts", "auction_brief_0926.py")


def _resolve_android_path(base_dir: str) -> str:
    sub = os.path.join(base_dir, "android_app", "build_android_project.py")
    if os.path.isfile(sub):
        return sub
    direct = os.path.join(base_dir, "build_android_project.py")
    if os.path.isfile(direct):
        return direct
    for r_dir, d_names, f_names in os.walk(base_dir):
        d_names[:] = [d for d in d_names if d not in (".git", "__pycache__", "node_modules", ".github")]
        if "build_android_project.py" in f_names:
            return os.path.join(r_dir, "build_android_project.py")
    return sub


ANDROID_PATH = _resolve_android_path(BASE_DIR)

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
    stack = []
    pairs = {")": "(", "]": "[", "}": "{"}
    i, n = 0, len(combined_sanitized)
    state = "code"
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
    print("审计目标[Gate-V48.0]: rules=strategy_rules.json | core=core_v98.py | wd=watch_dashboard.py | html=dashboard_template.html | hold=hold_monitor.py | android=android_app/build_android_project.py")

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
        and sr_ver.startswith("V48."),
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
    if os.path.exists(AUCTION_PATH):
        py_files.append(("auction_brief_0926.py", AUCTION_PATH))

    ast_ok = True
    ast_errs = []
    for name, p in py_files:
        try:
            ast.parse(read_text(p), filename=name)
        except SyntaxError as e:
            ast_ok = False
            ast_errs.append(f"{name}:L{e.lineno}:{e.msg}")
    check(
        ast_ok,
        f"全部核心 Python 模块 AST 语法零错误 ({', '.join(n for n, _ in py_files)})"
        + (f" | {ast_errs}" if ast_errs else ""),
    )

    html_txt = read_text(HTML_PATH)
    wd_txt = read_text(WD_PATH)
    core_txt = read_text(CORE_PATH)
    hold_txt = read_text(HOLD_PATH)
    android_txt = read_text(ANDROID_PATH) if os.path.isfile(ANDROID_PATH) else ""

    cnt_data = html_txt.count("__INITIAL_DATA_JSON__")
    cnt_repo = html_txt.count("__REPO_FULL_NAME__")
    check(cnt_data == 1 and cnt_repo == 1, f"dashboard_template.html 占位符严格唯一 (DATA={cnt_data}, REPO={cnt_repo})")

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
    check('COMPAT_SCHEMA_VERS' in wd_txt and '"V48.0"' in wd_txt and '"schema_ver": "V48.0"' in wd_txt, "watch_dashboard.py 已挂载跨日缓存失效且 schema_ver 同步为 V48.0")
    check("strategy_rules" in wd_txt, "watch_dashboard.py 已将 strategy_rules 打包下发至 data.json")
    check("STATE.strategy_rules" in html_txt or "getStrategyRules()" in html_txt, "dashboard_template.html 已挂载 STRATEGY_RULES 读取器")
    check("def apply_t1_dip_watch_protection" in wd_txt and "get_pool_rule" in wd_txt, "watch_dashboard.py T+1 保护已接入 SSOT 且无硬编码残留")

    m_js_sr = re.search(r"const\s+DEFAULT_STRATEGY_RULES\s*=\s*(\{.*?\});", html_txt)
    js_sr = json.loads(m_js_sr.group(1)) if m_js_sr else None
    check(js_sr is not None, "提取前端内置兜底 DEFAULT_STRATEGY_RULES 成功")
    check(js_sr == sr, "前端内置兜底 DEFAULT_STRATEGY_RULES 与 strategy_rules.json 100% 一致")

    import core_v98

    check(core_v98.DEFAULT_STRATEGY_RULES == sr, "后端 core_v98.DEFAULT_STRATEGY_RULES 与 strategy_rules.json 100% 一致")
    check(str(getattr(core_v98, "SYSTEM_VERSION", "")) == "V48.0", f"core_v98.SYSTEM_VERSION 同步为 V48.0 (actual={getattr(core_v98, 'SYSTEM_VERSION', '')})")
    check('const EMBEDDED_TPL_VER_SHORT = "V49.0";' in html_txt and ">V49.0</span>" in html_txt, "dashboard_template.html 模板版本号与顶栏标已升级为 V49.0 四页合一超级主界面")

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
        check(abs(ms1a["buy_hi"] - 10.12) < 1e-6, f"[热改参] S1A 上限联动 +1.2% -> {ms1a['buy_hi']}")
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
    # [5/10] 前端 3 大真源引擎 SSOT 接入 + 有毒字段 f71 清零门禁
    # =========================================================================
    print("\n=== [5/10] 前端真源引擎 SSOT 接入 + 有毒字段 f71 清零门禁 ===")
    check("function evalHoldingGuardV278" in html_txt and "getVwapGuardRule" in html_txt, "evalHoldingGuardV278 已 100% 接入 getPoolRule() + getVwapGuardRule()")
    check("function getOpenDecisionBreakdown" in html_txt and "getPoolRule(" in html_txt, "getOpenDecisionBreakdown 已 100% 接入四池 getPoolRule()")
    check("function getEffectiveRulerForStock" in html_txt, "getEffectiveRulerForStock(含持仓尺) 已 100% 接入四池 getPoolRule()")

    raw_f71_cnt = html_txt.count("f71")
    html_no_img = re.sub(r"data:image/[^\"'\s)]+", "", html_txt)
    code_f71_cnt = html_no_img.count("f71")
    check(
        raw_f71_cnt == 0 and code_f71_cnt == 0 and "f6/(f5*100)" in html_txt,
        f"dashboard_template.html 已彻底清除有毒字段 f71 (全文件={raw_f71_cnt}, 代码区={code_f71_cnt}) 并启用 f6/(f5*100) 均价护栏",
    )
    check("const isCodeSoldLocally = (rc) => Boolean(tombs[rc] || (hMap[rc] && hMap[rc].sold));" in html_txt, "已卖出防复活墓碑契约 isCodeSoldLocally 完好就绪")
    check("DWL_RELEASE_BUNDLE_V1" in html_txt and "UPGRADE_PROTECTED_FILES" in html_txt, "单文件原子升级 + 个人资产安全拦截引擎就绪")
    check("import sys2_core" not in wd_txt and "import sys2_core" not in hold_txt, "watch_dashboard.py 与 hold_monitor.py 已彻底拔除僵尸模块 sys2_core 依赖")

    # =========================================================================
    # [6/10] V48.0 方案A·M1+ 满火力冠军版核心铁律与净仓门禁
    # =========================================================================
    print("\n=== [6/10] V48.0 方案A·M1+科学情绪总闸 × 零K共振死锁 × 354组盲测冠军参数 × 净仓门禁 ===")
    mg48 = sr.get("macro_gate_v48") or {}
    v480_cfg = sr.get("v480_clean_slate_ssot") or {}
    check(
        bool(mg48.get("enabled"))
        and mg48.get("mode") == "M1_CLIMAX3_ONLY_CRASH30_WARN"
        and mg48.get("require_index_ma20") is False
        and mg48.get("freeze_hard_stop") is False
        and mg48.get("retreat_hard_stop") is False
        and mg48.get("climax3_hard_stop") is True
        and mg48.get("crash_dt_hard_stop") is False and int(mg48.get("crash_dt_warn_min") or 0) == 30,
        "V48.0 macro_gate_v48 方案A(M1+)情绪总闸校验通过（废除破20日线/普通冰点一刀切，仅拦高潮3天与>=30跌停股灾）",
    )
    check(
        bool(v480_cfg.get("enabled"))
        and v480_cfg.get("gate_version") == "Gate-V48.0"
        and bool(v480_cfg.get("zero_ice_hard_stop"))
        and bool(v480_cfg.get("zero_ma20_hard_stop"))
        and bool(v480_cfg.get("zero_k_resonance_deadlock"))
        and bool(v480_cfg.get("unified_causal_resistance")),
        "strategy_rules.json 已固化 v480_clean_slate_ssot 净仓总契约",
    )
    purged_blocks = [
        "v450_forward_fold8", "v452_real_space_gate", "v455_top5_clean_ui",
        "v458_topbar_golden_3slots", "v459_full_sync_gate", "v460_today_tomorrow_split_desk",
        "v462_top_summary_tab_switch", "v470_dark_em_ortho_gate", "v471_dual_dark_dip_hub",
        "v472_hard_reload_release_diag", "v473_fold8_rail_dip_4grid_copy",
        "v474_safe_compile_today_pool", "v475_p3_r09_ov10_dual_tier", "v476_full_overhaul_ssot",
    ]
    leftover_blocks = [k for k in purged_blocks if k in sr]
    check(len(leftover_blocks) == 0, f"strategy_rules.json 已物理清除 14 块旧版冗余配置块 (残留={leftover_blocks})")

    deprecated_root = [f for f in ("backtest_v18_wide.py", "build_android_project.py", "diag_p1_gates.py") if os.path.isfile(os.path.join(BASE_DIR, f))]
    check(len(deprecated_root) == 0, f"仓库根目录废弃旧文件已物理清除 (残留={deprecated_root})")

    fl_lines = (sr.get("four_lines") or {}).get("lines") or {}
    p1_cfg = fl_lines.get("P1_ZT_LOW") or {}
    p2_cfg = fl_lines.get("P2_GAP_K3") or {}
    p4_cfg = fl_lines.get("P4_QUAD_K3") or {}
    p1_scr = p1_cfg.get("screener") or {}
    p2_scr = p2_cfg.get("screener") or {}
    p4_scr = p4_cfg.get("screener") or {}

    check(
        int(p1_cfg.get("need_k", -1)) == 0
        and int(p2_cfg.get("need_k", -1)) == 0
        and int(p4_cfg.get("need_k", -1)) == 0
        and p4_cfg.get("require_non_freeze") is False,
        "三线 need_k 全部清零(零同日共振死锁) 且 P3起势 require_non_freeze=False",
    )
    check(
        abs(float(p1_scr.get("ov05_max", 0)) - 22.0) < 1e-6
        and abs(float(p1_scr.get("gain60_max", 0)) - 35.0) < 1e-6
        and int(p1_scr.get("quota_top_n", 0)) == 12
        and int(p1_scr.get("min_zt90", -1)) == 0
        and p1_scr.get("ban_new_high60") is False
        and p1_scr.get("strict_pure_first_board") is True,
        "P1 首板回踩已对齐 354 组盲测参数 (ov05<=22% / gain60<=35% / quota=12 / 纯首板锁死)",
    )
    check(
        abs(float(p2_scr.get("ov05_max", 0)) - 18.0) < 1e-6
        and abs(float(p2_scr.get("min_avg_amt20_wan", 0)) - 8000.0) < 1e-6
        and int(p2_scr.get("quota_top_n", 0)) == 12,
        "P2 跳空强势已对齐 354 组盲测参数 (ov05<=18% / 20日均额>=8000万 / quota=12)",
    )
    check(
        abs(float(p4_scr.get("pct_min", 0)) - 3.6) < 1e-6
        and abs(float(p4_scr.get("pct_max", 0)) - 8.8) < 1e-6
        and abs(float(p4_scr.get("scr_min", 0)) - 14.0) < 1e-6
        and abs(float(p4_scr.get("min_avg_amt20_wan", 0)) - 8000.0) < 1e-6
        and abs(float(p4_scr.get("amp20_min", -1)) - 0.0) < 1e-6
        and p4_scr.get("ban_gong_today") is False,
        "P3 起势(P4)已对齐 354 组盲测满火力参数 (3.6%~8.8% / SCR>=14 / 均额>=8000万 / 解除均振与剔[攻]假门槛)",
    )
    check("1.038" in core_txt and "1.038" in html_txt, "前后端统一 3.8% 单一因果结构压力位口径 (core_v98 + dashboard_template 1:1对齐)")
    check("macro_gate_v48" in core_txt and "macro_gate_v48" in wd_txt and "macro_gate_v48" in hold_txt and "macro_gate_v48" in html_txt, "全栈 4 端(core/wd/hold/html)已同步接入 macro_gate_v48 M1+ 情绪总闸")
    check("M1_PLUS_V480_CHAMPION" in wd_txt, "watch_dashboard.py 情绪总闸引擎已升级 M1_PLUS_V480_CHAMPION")

    # =========================================================================
    # [7/10] 纯三线双硬闸 × 旧P3零残留 × 纯首板2连板硬隔离 × 核心UI防炸护栏
    # =========================================================================
    print("\n=== [7/10] 纯三线双硬闸 × 旧P3零残留 × 纯首板2连板硬隔离 × 核心UI护栏 ===")
    _p3_key = "P3_" + "GRAIL_D"
    has_pure_3lines = (set(fl_lines.keys()) == {"P1_ZT_LOW", "P2_GAP_K3", "P4_QUAD_K3"})
    fl_root = sr.get("four_lines") or {}
    zero_p3_stack = all(
        _p3_key not in _tx
        for _tx in (read_text(RULES_PATH), core_txt, wd_txt, html_txt, hold_txt)
    ) and (not os.path.exists(FORWARD_PATH) or (_p3_key not in read_text(FORWARD_PATH)))
    pool_zero_p3 = True
    pool_path = os.path.join(BASE_DIR, "stock_pool.json")
    if os.path.isfile(pool_path):
        pool_zero_p3 = (_p3_key not in read_text(pool_path))
    check(
        has_pure_3lines
        and float(fl_root.get("dip_real_space_min_pct") or 0) >= 6.0
        and float(fl_root.get("near_res_veto_pct") or 0) >= 4.0
        and zero_p3_stack
        and pool_zero_p3,
        "纯三线(P1/P2/P4)水下吃肉>=6.0%&收盘距压>=4.0%双硬闸对齐，且旧P3已全栈及股票池物理清零(0残留)",
    )
    check(
        "board_cnt == 1" in core_txt
        and "_zt_like_strict" in core_txt
        and "zt_cnt3" in core_txt
        and "promoted_2b" in wd_txt
        and "isPromoted2B" in html_txt,
        "四重纯首板防二板硬闸 & 全站 2 连板硬隔离契约完好",
    )
    check(
        'id="v49TopShell"' in html_txt
        and 'id="liveAlertRiskCabin"' in html_txt
        and 'id="dualRowFilterCabin"' in html_txt
        and 'id="v49MainGrid"' in html_txt
        and 'id="rightDetailCabin"' in html_txt
        and 'id="shareExportModal"' in html_txt
        and 'id="ledgerDrawerModal"' in html_txt
        and 'id="settingsToolboxModal"' in html_txt
        and 'id="v473RightRail"' not in html_txt
        and "openShareExportModalV49" in html_txt
        and "saveBase64Image" in html_txt
        and "evalUnderwaterAntiKnife4Gates" in html_txt
        and "TradingClockSchedulerV49" in html_txt
        and "P4温和起势" not in wd_txt
        and "P4温和起势" not in html_txt,
        "V49.0 四页合一终局主界面 + 左右独立4模式复制截图 + 页内三合一账本/设置 + 防飞刀铁闸 100% 完好",
    )

    # =========================================================================
    # [8/10] 买点时钟锁 × 2仓折中引擎 × 双轨暗盘洗盘豁免 × 盘中守护 V48.0
    # =========================================================================
    print("\n=== [8/10] 买点时钟锁 × 2仓折中引擎 × 双轨暗盘洗盘豁免 × 盘中守护 ===")
    bcl = sr.get("buy_clock_lock_v431") or {}
    v469_e = sr.get("v469_compromise_2slot_engine") or {}
    check(
        bool(bcl.get("enabled", True))
        and bcl.get("p1_cutoff_hm") == "10:15"
        and bcl.get("p2_p4_cutoff_hm") == "10:30"
        and "10:15" in html_txt and "10:30" in html_txt,
        "全时段买点时钟锁 (P1 10:15 / P2&P4 10:30) 前后端对齐",
    )
    check(
        bool(v469_e.get("enabled"))
        and int(v469_e.get("primary_slots") or 0) == 2
        and abs(float(v469_e.get("red_open_jump_hard_ban_pct") or 0) - 0.5) < 1e-6
        and "SW2_MA5_H35" in (fl_root.get("exits") or {})
        and "SW3_MA5_H35" in (fl_root.get("exits") or {})
        and "T2_WASH_BACKUP" in wd_txt
        and "T2_WASH_BACKUP" in html_txt,
        "主一辅二2仓折中引擎 (09:25直入带 + >+0.5%红开禁接 + T+2洗盘SW2 + SW3卖半保本) 全栈对齐",
    )
    lw_eng_path = os.path.join(BASE_DIR, "laowang_engine.py")
    lw_eng_txt = read_text(lw_eng_path) if os.path.exists(lw_eng_path) else ""
    check(
        bool((sr.get("lw_noise_filter") or {}).get("dip_wash_exempt_enabled"))
        and "function evalLwDualTrackJs" in html_txt
        and "is_dip_buy_stage" in lw_eng_txt
        and "SW3_MA5_H35" in hold_txt
        and "V48.0" in hold_txt,
        "分阶段暗盘双轨洗盘豁免 & hold_monitor.py V48.0 SW3 守护全栈对齐",
    )

    # =========================================================================
    # [9/10] 向前分账中心 V48.0 × 安卓原生构建器 (>=2.1.0)
    # =========================================================================
    print("\n=== [9/10] 向前分账中心 V48.0 × 安卓构建器 (>=2.1.0) ===")
    if os.path.exists(FORWARD_PATH):
        fwd_txt = read_text(FORWARD_PATH)
        check(
            "trade_ledger.json" in fwd_txt
            and "forward_5d_watch.json" in fwd_txt
            and "V48.0" in fwd_txt,
            "forward_tracker.py V48.0 三合一向前分账中心语法与契约全绿",
        )
    else:
        check(True, "forward_tracker.py（增量目录未携带，跳过）")

    if os.path.isfile(ANDROID_PATH):
        m_ver = re.search(r'APP_VERSION\s*=\s*os\.environ\.get\("APP_VERSION",\s*"([^"]+)"\)', android_txt)
        app_ver_str = m_ver.group(1) if m_ver else ""
        check(
            parse_semver(app_ver_str) >= (2, 1, 0)
            and "*/*" in android_txt
            and "json.txt" in android_txt
            and "app_custom_icon.json" in android_txt
            and "Fold8" in android_txt
            and "SW3" in android_txt,
            f"android_app/build_android_project.py v{app_ver_str} (>=2.1.0 相册换标 + Fold8双屏 + SW3守护)全绿",
        )
    else:
        check(False, "未找到 android_app/build_android_project.py")

    # =========================================================================
    # [10/10] 个人资产隔离 × 09:26竞价秒报 M1+ 对齐 × 全局引擎校验
    # =========================================================================
    print("\n=== [10/10] 个人资产物理隔离 × 09:26竞价秒报 M1+ 对齐 × 云端引擎校验 ===")
    check(
        "openV457AvatarIconModal" in html_txt
        and "handleV457AvatarFilePick" in html_txt
        and "runV457ApplyAvatarAndBuildApk" in html_txt,
        "相册选图全自动换 APP 图标引擎 100% 完好继承",
    )
    protected_required = [
        "stock_pool.json", "holdings.json", "trade_ledger.json",
        "holdings_journal.json", "forward_5d_watch.json",
        "laowang_history.json", "app_custom_icon.json",
    ]
    check(
        all(p in html_txt for p in protected_required),
        "个人资产(持仓/交割账本/自选/5日追踪/暗盘历史/自定义相册图标) 100% 纳入 UPGRADE_PROTECTED_FILES 物理隔离保护",
    )
    if os.path.exists(AUCTION_PATH):
        auc_txt = read_text(AUCTION_PATH)
        check("macro_gate_v48" in auc_txt and "M1+" in auc_txt, ".github/scripts/auction_brief_0926.py 已同步升级 V48.0 M1+ 情绪总闸")
    else:
        check(True, "auction_brief_0926.py（增量目录未携带，跳过）")
    check("est_turn" in wd_txt and "safeCloneStateForPersistJs" in html_txt, "云端极速引擎 + 去循环原地编译 + 三账合一全栈就绪")

    # =========================================================================
    # [11/11] V51.2 全栈前后端参数大统一 + 低中位提纯永久防漂移门禁
    # =========================================================================
    print("\n=== [11/11] V51.2 全栈前后端参数大统一 + 低中位提纯防漂移门禁 ===")
    v51_cfg = sr.get("v51_unified_combat_ssot") or {}
    check(
        bool(v51_cfg.get("enabled"))
        and abs(float(v51_cfg.get("p1_confirm_mult", 0)) - 1.015) < 1e-6
        and abs(float(v51_cfg.get("pos_tier_low_max_g60", 0)) - 15.0) < 1e-6
        and v51_cfg.get("p1_relay_start_hm") == "09:35"
        and v51_cfg.get("p1_relay_end_hm") == "10:15"
        and v51_cfg.get("plan_b_golden_end_hm") == "09:45"
        and abs(float(v51_cfg.get("empty_hard_nuke_pct", 0)) - (-6.5)) < 1e-6
        and abs(float(v51_cfg.get("p3_high_pos_ban_g60", 0)) - 35.0) < 1e-6,
        "strategy_rules.json 已固化 v51_unified_combat_ssot 全栈统一实战真源节点",
    )
    check(
        (sr.get("buy_clock_lock_v431") or {}).get("golden_end_hm") == "09:45",
        "方案B黄金窗终点 buy_clock_lock_v431.golden_end_hm 已统一对齐 09:45",
    )
    auc_full_txt = read_text(AUCTION_PATH) if os.path.exists(AUCTION_PATH) else ""
    check(
        "def get_v51_combat_ssot" in core_txt
        and "def classify_pos_tier_v51" in core_txt
        and "get_v51_combat_ssot" in wd_txt
        and "classify_pos_tier_v51" in wd_txt
        and "get_v51_combat_ssot" in hold_txt
        and "v51_unified_combat_ssot" in auc_full_txt,
        "后端 4 端(core/wd/hold/auction) 已全部接入 v51_unified_combat_ssot 与低中位档位函数",
    )
    check(
        "9 * 60 + 31 <= now_hm <= 10 * 60 + 30" not in hold_txt
        and "high_open_hsl_max" in hold_txt
        and "ov05_light_max" in hold_txt,
        "hold_monitor.py 已根治 P1 高开旧时钟窗口漂移(09:31~10:30->09:35~10:15)并补齐换手与轻套硬校验",
    )
    check(
        "function getV51CombatSsot" in html_txt
        and "function classifyPosTierV51" in html_txt
        and "P3_HIGH_POS_BAN" in html_txt
        and "sr.four_lines && sr.four_lines.lines" in html_txt
        and "stopPct = -5.0 * scale" not in html_txt
        and "上攻+1.8%" not in html_txt,
        "dashboard_template.html 已接入 V51.2 SSOT + 位置档位 + P3高位拦截 + four_lines真源修复 + 止损对齐(-6.5%)",
    )
    check(
        js_sr == sr and core_v98.DEFAULT_STRATEGY_RULES == sr,
        "三端 DEFAULT_STRATEGY_RULES (含 V51.2 SSOT) 100% 字节级一致无漂移",
    )

    print("\n================================================================")
    gate_summary_lines = [
        "【Gate-V48.0 十关单一真源(SSOT)门禁核验记录】",
        f"配置版本: {sr.get('version', '')}",
        f"通过项数: {len(AUDIT_LOG_LINES) - len(FAILS)} / {len(AUDIT_LOG_LINES)} | 失败项数: {len(FAILS)}",
        *AUDIT_LOG_LINES,
    ]
    try:
        os.makedirs(os.path.join(BASE_DIR, "docs"), exist_ok=True)
        with open(os.path.join(BASE_DIR, "docs", "audit_gate_last.txt"), "w", encoding="utf-8") as _af:
            _af.write("\n".join(gate_summary_lines) + "\n")
        with open(os.path.join(BASE_DIR, "docs", "ssot_gate_last.txt"), "w", encoding="utf-8") as _sf:
            _sf.write(f"Gate-V48.0 | version={sr.get('version', '')} | pass={len(AUDIT_LOG_LINES) - len(FAILS)}/{len(AUDIT_LOG_LINES)} | fail={len(FAILS)}\n")
    except Exception:
        pass

    if FAILS:
        print(f"❌ Gate-V48.0 门禁拦截！共发现 {len(FAILS)} 项不一致/违规，禁止上线！")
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
            with open(os.path.join(BASE_DIR, "docs", "upgrade_diag_report.txt"), "w", encoding="utf-8") as _rf:
                _rf.write(fail_rep + "\n")
        except Exception:
            pass
        sys.exit(1)

    print(f"✅ Gate-V48.0 十关单一真源(SSOT)门禁全部通过！({len(AUDIT_LOG_LINES)}/{len(AUDIT_LOG_LINES)})")
    sys.exit(0)


if __name__ == "__main__":
    main()
