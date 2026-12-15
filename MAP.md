# D-WatchList 工程地图 (MAP.md · V47.2 真穿透强刷闭环 × GitHub发布栏TXT自动排查 SSOT)

- `strategy_rules.json`: 全站唯一真源配置（纯三线 `P1_ZT_LOW` / `P2_GAP_K3` / `P4_QUAD_K3`，`v471_dual_dark_dip_hub` 双轨暗盘豁免 + 水下保皇冠 + `🎯低吸窗`，`v472_hard_reload_release_diag` 升级穿透强刷与发布栏 TXT 排查契约）
- `core_v98.py`: 核心算子与发布诊断引擎（`compute_v10_series` 四图12单字/300日160档筹码/纯三线掩码/战力总分 R0 + `publish_github_diag_release_py` 自动提取 Token 向 GitHub Releases 发布可下载 `.txt` 报告）
- `laowang_engine.py`: 明暗盘三层透视与15分×3分波段差分引擎（T0 严卡负暗盘 vs T+1/T+2 浅绿洗盘 `>-4.5%` 豁免标 `🌊水下洗盘承接`）
- `watch_dashboard.py`: 云端36线程极速选股、`docs/index.html` & `docs/data.json` 生成器 + `docs/upgrade_diag_report.txt` 编译自检与 GitHub 发布栏 TXT 自动上传（含崩溃堆栈直发保护）
- `dashboard_template.html`: 驾驶舱单页前端（`EMBEDDED_TPL_VER_SHORT` DOM 版本真源戳、`waitAndHardReloadNewHtml` Pages 实况探针穿透强刷、`maybeAutoReloadOnVersionMismatch` 跨设备自动切新版、前端直发/一键下载升级排查 TXT、底部5键 `🎯低吸窗`）
- `hold_monitor.py`: 盘中持仓/待买水位守护（钉钉关键词 & PushPlus 微信推送，对齐 SW3/SW2、水下浅绿暗盘买点推送与 10:15/10:30 断电锁）
- `forward_tracker.py`: 向前分账三合一中心（实盘账本 × 4时段结算 × 5日追踪 -> `docs/forward.html`）
- `audit_ssot.py`: Gate-V47.2 十关自动化打假门禁（支持 `build_android_project.py` 子目录智能寻址、门禁拦截自动向 GitHub Releases 上传失败排查 TXT）
- `backtest_6y.py`: 零丢数满血6年(2021~2026)全主板20分片穷举与真实2仓锁槽复利PK引擎
