# D-WatchList 工程地图 (MAP.md · V47.1 分阶段双轨洗盘豁免 × 低吸集中专窗 SSOT)

- `strategy_rules.json`: 全站唯一真源配置（纯三线 `P1_ZT_LOW` / `P2_GAP_K3` / `P4_QUAD_K3`，`v471_dual_dark_dip_hub` 双轨暗盘排雷：T0选股拉升日 `ap_wan<0` 零容忍防出货，T+1/T+2水下低吸日放行暗盘 `>-4.5%` & 合计 `>-5.5%` 浅绿洗盘 + 5日主力为正保皇冠 + 独立 `🎯低吸窗`）
- `core_v98.py`: 核心算子引擎（`compute_v10_series` 四图12单字/300日160档对数筹码/纯三线掩码/`p1p2_dual_mask` & `p2p4_dual_mask` 双共振/0~100战力总分 R0）
- `laowang_engine.py`: 明暗盘三层透视与15分×3分波段差分引擎（`evaluate_laowang_three_layers` 按 `t0_new` vs `t1_buy`/`t2_buy` 双轨裁决，水下低吸浅绿洗盘标 `🌊水下洗盘承接` 不误亮红灯）
- `watch_dashboard.py`: 云端36线程极速选股、六维诊股 `dip_wash` 免砍49分、`laowang_history.json` 最新时间戳零时差同步与 `docs/data.json` 生成器
- `dashboard_template.html`: 驾驶舱单页前端（新增底部5键导航与顶栏直达 `🎯低吸窗` 跨三线集中展示 T+1/T+2 在带直吸/待回踩/过点复盘，`evalLwDualTrackJs` 双轨自愈、`🌊水下锁筹·保皇冠`、7套高定主题、万能一键导入）
- `hold_monitor.py`: 盘中持仓/待买水位守护（钉钉关键词 & PushPlus 微信推送，对齐 SW3/SW2、水下浅绿暗盘买点正常推送与 10:15/10:30 断电锁）
- `forward_tracker.py`: 向前分账三合一中心（实盘账本 × 4时段结算 × 5日追踪 -> `docs/forward.html`）
- `audit_ssot.py`: Gate-V47.1 十关自动化打假门禁（三端 SSOT 字节级对齐、JS 严格语法、零 P3 残留、V47.1 双轨豁免与低吸窗契约断言）
- `backtest_6y.py`: 零丢数满血6年(2021~2026)全主板20分片穷举与真实2仓锁槽复利PK引擎
