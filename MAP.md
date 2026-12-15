# D-WatchList 工程地图 (MAP.md · V47.2 GitHub自动发布排查TXT × 双轨洗盘豁免 × 低吸专窗 SSOT)

- `strategy_rules.json`: 全站唯一真源配置（纯三线 `P1_ZT_LOW` / `P2_GAP_K3` / `P4_QUAD_K3`，`v471_dual_dark_dip_hub` 双轨暗盘排雷，`v472_upgrade_diag_txt` GitHub 排查 TXT 自动发布配置）
- `core_v98.py`: 核心算子引擎（`SYSTEM_VERSION="V47.2"`，`compute_v10_series` 四图12单字/300日160档筹码/纯三线掩码/双共振/0~100战力总分 R0）
- `laowang_engine.py`: 明暗盘三层透视与15分×3分波段差分引擎（`evaluate_laowang_three_layers` 按 `t0_new` vs `t1_buy`/`t2_buy` 双轨裁决，水下低吸浅绿洗盘标 `🌊水下洗盘承接` 不误亮红灯）
- `watch_dashboard.py`: 云端36线程极速选股、`docs/data.json` 生成器 + V47.2 `write_upgrade_diag_report_txt` / `publish_diag_txt_to_github_release`（自动落盘 `docs/upgrade_diag_report.txt` 并发布 `upgrade-diag-latest` GitHub Release 附件）
- `dashboard_template.html`: 驾驶舱单页前端（V47.2 万能一键导入同步原子提交 `docs/upgrade_diag_report.txt` + 自动发布诊断 Release + 弹窗「🩺 读取/下载排查 TXT」与「💾 下载 TXT」+ 失败自动生成排查 TXT + 底部5键导航 `🎯低吸窗`）
- `hold_monitor.py`: 盘中持仓/待买水位守护（钉钉关键词 & PushPlus 微信推送，对齐 SW3/SW2、水下浅绿暗盘买点正常推送与 10:15/10:30 断电锁）
- `forward_tracker.py`: 向前分账三合一中心（实盘账本 × 4时段结算 × 5日追踪 -> `docs/forward.html`）
- `audit_ssot.py`: Gate-V47.2 十关自动化打假门禁（三端 SSOT 字节级对齐、JS 严格语法、零 P3 残留、V47.1 双轨豁免与低吸窗、V47.2 排查 TXT 自动发布契约，并落盘 `docs/ssot_gate_last.txt`）
- `backtest_6y.py`: 零丢数满血6年(2021~2026)全主板20分片穷举与真实2仓锁槽复利PK引擎
