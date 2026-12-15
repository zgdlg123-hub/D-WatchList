# D-WatchList V47.6+ × V4 无人值守工程定位地图 (MAP.md)
> 架构版本：`V47.6_DUAL_STICKY_P1_PURE1B_ISO_SSOT` ｜ 纯三线（P1纯首板 / P2跳空强势 / P3起势）｜ 全维度6年本地量化数据库 V2.0

## 一、全维度6年本地量化数据库与加速底座
- `market_data_vault.py`：V2.0 全维度6年本地量化库引擎——按年存储双轨K线(`kline_YYYY.parquet`)、企业档案/行业/概念/财务基本面(`stock_fundamentals.parquet`)、预计算35+项技术与筹码指标(`indicators_YYYY.parquet` + `latest_indicators_snapshot.parquet`)、7大指数(`benchmarks_6y.parquet`)、每日冰点宽度(`market_breadth_6y.parquet`)与交易日历(`trade_calendar_6y.parquet`)；提供 `LocalMarketVault` 实现「历史本地直读 + 当天/近尾联网补差」。
- `.github/workflows/market_vault_sync.yml`：首次6年全量建库 + 交易日 15:35 自动增量保鲜 + 除权日本地无损校准历史前复权因子 + 发布至 GitHub Release `market-data-6y-vault` + 输出体检报告 `docs/vault_health_report.txt`。

## 二、核心策略、看板与回测引擎
- `strategy_rules.json`：全站唯一参数真源（P1四重纯首板、P2跳空、P3起势方案1+2合一、双硬闸>=6%、SW3卖半、买点时钟锁、V47.6门禁配置）。
- `core_v98.py`：核心因果算子、300日160档筹码峰与 `fetch_daily_kline` 本地库优先直读通道（历史秒读本地、当天实时拼接）、`get_local_fundamental` 基本面直读器与 Releases 排查报告发布器。
- `laowang_engine.py`：分阶段明暗盘双轨去噪（T0严卡 / T+1&T+2水下浅绿洗盘 `>-4.5%` 豁免）与15分×3分波段差分。
- `watch_dashboard.py`：36线程纯三线直通选股、`promoted_2b` 昨选晋级2板标清、静态页直编与发布栏 TXT 排查报告生成。
- `dashboard_template.html`：V47.6 双排吸顶工具栏(`#v476StickyDualBar`)、持仓纪律栏(`#v476HoldDisciplineBar`)、2×2四宫格、全天候昨选/今选硬物理隔离、右侧胶囊顶部「🏠 首页」键(`#rrHomeBtn`)、全窗独立4模式复制与7套主题。
- `backtest_6y.py`：6年全主板20分片双轨复权2仓锁槽复利回测引擎（无缝直读 `LocalMarketVault`，缺库自动回退网络）。
- `forward_tracker.py`：三合一向前分账中心（实盘账本 / 战绩结算 / 5日追踪）。
- `hold_monitor.py`：PushPlus 微信 / 钉钉盘中6档水位、SW3卖半与买点断电锁推送。
- `audit_ssot.py`：Gate-V47.6 十关全栈单一真源自动化门禁。

## 三、V4 无人值守自动化工作流（`.github/`）
- `system.yml`：自动拉取近2年本地行情库与基本面库 → 过十关门禁 → 选股/保鲜 → `web_fuse_guard.py` 网页防炸保险丝 → 上线 Pages。
- `backtest_wide.yml`：20路并发自动拉取 `market-data-6y-vault` 本地秒跑6年全矩阵回测并发布 TXT。
- `mobile_qa_guard.yml` + `mobile_qa_robot.py`：Playwright 390×844 手机竖屏全自动点击验收并截图发 Releases。
- `auto_brief_and_review.yml` + `auction_brief_0926.py` / `daily_review_1520.py`：交易日 09:26 竞价微信秒报 + 15:20 盘后自动复盘记账 JSON。
- `notify_wechat.yml` + `notify_wechat.py`：全链路微信播报、APK一键直链与失败步骤反查。
