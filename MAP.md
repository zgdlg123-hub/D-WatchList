# D-WatchList V47.6 工程定位地图 (MAP.md)
> 架构版本：`V47.6_DUAL_STICKY_P1_PURE1B_ISO_SSOT` | 纯三线（P1纯首板 / P2跳空强势 / P3起势）| 全站单一真源(SSOT)

- `strategy_rules.json`：全站唯一参数真源（P1四重纯首板、P2跳空、P3起势方案1+2合一、双硬闸>=6%、SW3卖半、买点时钟锁、V47.6门禁配置）
- `core_v98.py`：核心因果算子与 300 日 160 档筹码峰；`compute_v10_series` 实现 `_zt_like_strict` + `board_cnt==1` + `zt_cnt3<=1` + `prev_pct<9.5%` 四重纯首板拦截与 `publish_github_diag_release_py` 发布栏 TXT 报告发布器
- `laowang_engine.py`：分阶段明暗盘双轨去噪（T0严卡 / T+1&T+2水下浅绿洗盘 `>-4.5%` 豁免）与 15分×3分波段差分
- `watch_dashboard.py`：36线程纯三线直通选股（斩断旧s1/s2贴牌后门）、`promoted_2b` 昨选晋级2板标清、静态页直编与发布栏 TXT 排查报告生成
- `dashboard_template.html`：V47.6 全新双排吸顶工具栏(`#v476StickyDualBar`)、专属持仓与纪律通知栏(`#v476HoldDisciplineBar`)、全端工整 2×2 四宫格、全天候昨选/今选硬物理隔离、精炼 6 键右侧悬浮胶囊、全窗独立 4 模式复制、Pages 双戳穿透强刷与 7 套主题
- `hold_monitor.py`：PushPlus 微信 / 钉钉盘中 6 档水位、SW3 卖半与买点断电锁推送
- `forward_tracker.py`：三合一向前分账中心（实盘账本 / 战绩结算 / 5 日追踪）
- `audit_ssot.py`：Gate-V47.6 十关全栈单一真源自动化门禁（含三端配置一致性、JS 递归词法校验、V47.6 全部整改断言）
- `backtest_6y.py`：6 年全主板 20 分片双轨复权 2 仓锁槽复利回测引擎
