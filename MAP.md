# D-WatchList 工程地图 (MAP.md · V47.5 P3方案1+2合一×轻套四核分级标清 SSOT)

- `strategy_rules.json`: 全站唯一真源配置（`V47.5_P3_R09_OV10_DUAL_TIER_SSOT`，纯三线 `P1_ZT_LOW` / `P2_GAP_K3` / `P4_QUAD_K3[展示名:P3起势]`；P3 升级为 R09 纯血三核 `pct_min=4.2% / turn_min=3.0% / amp20_min=4.0%` + `elite_ov05_max=10.0%` 轻套四核加分 `+2.5` + `v475_p3_r09_ov10_dual_tier` 契约）
- `core_v98.py`: 核心算子与发布诊断引擎（`SYSTEM_VERSION=V47.5`，因果 20 日均振幅 `amp20`、`line_p4_quad_mask` 三核去磨叽、`p4_elite_ov10_mask` 轻套四核及 R0 `+2.5` 加分 + `publish_github_diag_release_py` 自动发布 `DWL_Upgrade_Diag_V47.5.txt`）
- `laowang_engine.py`: 明暗盘三层透视与15分×3分波段差分引擎（T0 严卡负暗盘 vs T+1/T+2 浅绿洗盘 `>-4.5%` 豁免标 `🌊水下洗盘承接`）
- `watch_dashboard.py`: 云端36线程极速选股、透传 `amp20 / is_p4_elite_ov10 / p4_tier_badge`、`docs/index.html` & `docs/data.json` 编译生成 + GitHub Releases 自动上传排查 TXT
- `dashboard_template.html`: V47.5 驾驶舱单页前端（`EMBEDDED_TPL_VER_SHORT=V47.5`，卡片/黄金Top3/低吸窗/今选池全量明标 `💎P3轻套四核(均振·近套)` vs `⚡P3三核起势(均振·近套)`、四宫格P3磁贴直显轻套/三核拆分、去循环直编、Fold8 小屏与右侧胶囊、Pages 实况探针穿透强刷）
- `hold_monitor.py`: 盘中持仓/待买水位守护（V47.5，钉钉/PushPlus 微信推送同步明标 `💎P3轻套四核` / `⚡P3三核起势`）
- `forward_tracker.py`: 向前分账三合一中心（V47.5，账本明标 `💎P3轻套四核` / `⚡P3三核起势` -> `docs/forward.html`）
- `audit_ssot.py`: Gate-V47.5 十关全栈单一真源(SSOT)自动化打假门禁（含 V47.5 P3 双层分级契约校验 + 门禁失败自动上传排查 TXT 至 GitHub 发布栏）
- `backtest_6y.py`: 零丢数满血6年(2021~2026)全主板20分片穷举与真实2仓锁槽复利PK引擎（V11 纯血4因子精测版）
