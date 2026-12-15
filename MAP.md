# D-WatchList 工程地图 (MAP.md · V47.3 折叠小屏×右浮胶囊×低吸明暗全览×2x2四宫格×全窗复制 SSOT)

- `strategy_rules.json`: 全站唯一真源配置（纯三线键 `P1_ZT_LOW` / `P2_GAP_K3` / `P4_QUAD_K3[展示名:P3起势(原P4)]`，`v471_dual_dark_dip_hub` 双轨暗盘豁免 + `v472_hard_reload_release_diag` 穿透强刷与发布栏TXT报告 + `v473_fold8_rail_dip_4grid_copy` 折叠小屏/右浮胶囊/四宫格/全窗复制契约）
- `core_v98.py`: 核心算子与发布诊断引擎（`compute_v10_series` 四图12单字/300日160档筹码/纯三线掩码/R0战力分 + `publish_github_diag_release_py` 自动向 GitHub Releases 发布可下载 `DWL_Upgrade_Diag_V47.3.txt`）
- `laowang_engine.py`: 明暗盘三层透视与15分×3分波段差分引擎（T0 严卡负暗盘 vs T+1/T+2 浅绿洗盘 `>-4.5%` 豁免标 `🌊水下洗盘承接`）
- `watch_dashboard.py`: 云端36线程极速选股、`docs/index.html` & `docs/data.json` 编译生成 + `docs/upgrade_diag_report.txt` 自检与 GitHub Releases 自动上传
- `dashboard_template.html`: V47.3 驾驶舱单页前端（三星 Fold8 Ultra 小屏重构、顶栏「📦升级」一键直达、`#v473RightRail` 右侧居中竖排悬浮胶囊栏、2×2 四宫格作战汇总、`🎯低吸窗` 达标亮色+未达标灰阶置底原因全览、`openWindowCopyModal` 全窗口复制模式、Pages 实况探针真穿透强刷）
- `hold_monitor.py`: 盘中持仓/待买水位守护（钉钉关键词 & PushPlus 微信推送，对齐 SW3/SW2、水下浅绿暗盘豁免与 10:15/10:30 断电锁）
- `forward_tracker.py`: 向前分账三合一中心（实盘账本 × 4时段结算 × 5日追踪 -> `docs/forward.html`）
- `audit_ssot.py`: Gate-V47.3 十关全栈单一真源(SSOT)自动化打假门禁（含 JS 语法检查、门禁失败自动上传排查 TXT 至 GitHub 发布栏）
- `backtest_6y.py`: 零丢数满血6年(2021~2026)全主板20分片穷举与真实2仓锁槽复利PK引擎
