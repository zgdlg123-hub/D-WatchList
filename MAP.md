# D-WatchList 工程地图 (MAP.md · V46.9 主一辅二折中定案 SSOT)

- `strategy_rules.json`: 全站唯一真源配置（纯三线 `P1_ZT_LOW` / `P2_GAP_K3` / `P4_QUAD_K3`，`v469_compromise_2slot_engine` 主一辅二三级买点分流：09:25竞价绿灯主战 + 平开<=+0.5%浅回踩黄灯可选 + 高开>+0.5%跳水硬封堵 + `T2_WASH_BACKUP` 空槽替补配 `SW2_MA5_H35`，双硬闸水下吃肉>=6.0%&收盘距压>=4.0%，静默关停0触发真牛追高）
- `core_v98.py`: 核心算子引擎（`compute_v10_series` 四图12单字/对数筹码/三线掩码/`p1p2_dual_mask` 跳空首板双剑共振 & `p2p4_dual_mask` 双共振/0~100战力总分 R0）
- `watch_dashboard.py`: 云端36线程极速选股、`YESTERDAY_T1` / `T2_WASH_BACKUP` / `TODAY_T0` 三池物理分流与 `docs/data.json`、`docs/index.html` 生成器
- `dashboard_template.html`: 驾驶舱单页前端（7套主题含水豚噜噜/Smartisan、2主仓各50%+顺位替补、🟢竞价主战/🟡浅回踩可选/🔵T+2补空槽三级灯号、三线汇总导航3卡片、万能一键导入与一键6年回测）
- `hold_monitor.py`: 盘中持仓/待买水位守护（钉钉关键词 & PushPlus 微信推送，对齐 SW3/SW2、10:15/10:30 断电锁与 >+0.5% 红开跳水禁推硬闸）
- `forward_tracker.py`: 向前分账三合一中心（实盘账本 × 4时段结算 × 5日追踪 -> `docs/forward.html`）
- `audit_ssot.py`: Gate-V46.9 十关自动化打假门禁（含三端 SSOT 字节级对齐、JS 严格语法、全栈零 P3 残留与 V46.9 主一辅二契约断言）
- `backtest_6y.py`: V46.9 零丢数满血6年(2021~2026)全主板20分片穷举与真实2仓锁槽10组正交PK引擎
