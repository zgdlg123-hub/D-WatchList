# D-WatchList 工程地图 (MAP.md · V47.0 明暗盘×东财正交排雷 SSOT)

- `strategy_rules.json`: 全站唯一真源配置（纯三线 `P1_ZT_LOW` / `P2_GAP_K3` / `P4_QUAD_K3`，`v470_dark_em_ortho_gate` 明暗盘×东财四维正交排雷：`<= -5.0%` 无条件沉底 + `🟢明洗暗吸` 真拆单保留皇冠 + `🟡双负/未豁免流出` 自动让出黄金三仓 + `v469_compromise_2slot_engine` 主一辅二 2仓50% + `T2_WASH_BACKUP` 空槽替补）
- `core_v98.py`: 核心算子引擎（`compute_v10_series` 四图12单字/对数筹码/三线掩码/`p1p2_dual_mask` 跳空首板双剑共振 & `p2p4_dual_mask` 双共振/0~100战力总分 R0）
- `watch_dashboard.py`: 云端36线程极速选股、`laowang_history.json` 最新收盘定稿时间戳优先零时差同步、三池物理分流与 `docs/data.json`、`docs/index.html` 生成器
- `dashboard_template.html`: 驾驶舱单页前端（明暗盘×东财5梯队正交排雷榜、盘前最新收盘距压基准锁、收盘破均价第4梯队拦截、7套主题含水豚噜噜/Smartisan、万能一键导入与一键6年回测）
- `hold_monitor.py`: 盘中持仓/待买水位守护（钉钉关键词 & PushPlus 微信推送，对齐 SW3/SW2、10:15/10:30 断电锁与 >+0.5% 红开跳水禁推硬闸）
- `forward_tracker.py`: 向前分账三合一中心（实盘账本 × 4时段结算 × 5日追踪 -> `docs/forward.html`）
- `audit_ssot.py`: Gate-V47.0 十关自动化打假门禁（三端 SSOT 字节级对齐、JS 严格语法、零 P3 残留、V47.0 正交排雷与隔夜暗盘契约断言）
- `backtest_6y.py`: 零丢数满血6年(2021~2026)全主板20分片穷举与真实2仓锁槽10组正交PK引擎
