# D-WatchList 工程地图 (MAP.md · V46.7 纯三线 SSOT)

- `strategy_rules.json`: 全站唯一真源配置（纯三线 `P1_ZT_LOW` / `P2_GAP_K3` / `P4_QUAD_K3`，双硬闸水下吃肉>=6.0%&收盘距压>=4.0%，买点时钟锁，SW3卖半；旧P3已物理清零）
- `core_v98.py`: 核心算子引擎（`compute_v10_series` 四图12单字/对数筹码/三线掩码/0~100战力总分 R0；`chip_lookback>350` 自动解锁全6年 `ov05_fast`）
- `watch_dashboard.py`: 云端36线程极速选股与 `docs/data.json`、`docs/index.html` 生成器
- `dashboard_template.html`: 驾驶舱单页前端（7套主题含水豚噜噜/Smartisan、顶栏黄金三仓+2替补、三线汇总导航3卡片、今明物理分舱、万能一键导入与 `triggerFull6yBacktestDirect` 一键6年回测）
- `hold_monitor.py`: 盘中持仓/待买水位守护（钉钉关键词 & PushPlus 微信推送，对齐 SW3 与 10:15/10:30 断电锁）
- `forward_tracker.py`: 向前分账三合一中心（实盘账本 × 4时段结算 × 5日追踪 -> `docs/forward.html`）
- `audit_ssot.py`: Gate-V46.7 十关自动化打假门禁（含三端 SSOT 字节级对齐、JS 严格语法与全栈零 P3 残留断言）
- `backtest_6y.py`: V46.7 零丢数满血6年(2021~2026)全主板20分片穷举引擎（4段重叠零截断拼接+二轮补拉+历史ST屏蔽+`P1+P2` vs `P2+P4` vs 单线对决+T+1真实锁槽账户曲线）
