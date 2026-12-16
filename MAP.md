# D-WatchList V48.0 × V4.3 极速双轨无人值守工程定位地图 (MAP.md)
> 架构版本：`V48.0_CLEAN_SLATE_M1_CHAMPION_SSOT`（方案A·M1+满火力总冠军）｜ 纯三线（P1纯首板 / P2跳空强势 / P3起势）｜ 全维度6年本地量化数据库 V2.2

## 一、V48.0 核心策略与净仓重构定标
- **M1+ 科学情绪总闸 (`macro_gate_v48`)**：彻底废除大盘破 20 日线与涨家 `<35%` 普通冰点一刀切红锁及 P3 冰点休战锁；仅拦截「连续 3 日高潮接棒（6 年盲测 PF 0.42）」与「全市场跌停 `>=30` 家极端系统性股灾」，弱市分歧照常严选前排 09:25 水下低吸（6 年严苛双边滑点 `+492.9%` / MaxDD `-15.4%` / 6 年全红）。
- **零 K 共振死锁**：三线 `need_k` 全部清零（P1/P2/P3 单票达标即可直买），根治孤狼日被共振家数锁死空仓。
- **354 组盲测冠军参数**：P1（纯首板锁死、近套 `<=22%`、60 日涨 `<=35%`、配额 12、解除 60 日新高与 90 日涨停死锁）、P2（近套 `<=18%`、20 日均额 `>=8000万`、配额 12）、P3 起势（涨 `3.6%~8.8%`、换手 `2.5%~6.8%`、保留 `SCR>=14` 去死水护城河、20 日均额 `>=8000万`、废除均振 4% 与剔 `[攻]` 假门槛）。
- **单一因果压力位 & 净仓瘦身**：前后端统一 `3.8%` 结构压力位阈值并动态读取 `strategy_rules.json`；物理清除 14 块旧版冗余配置块与历史废件（`backtest_v18_wide.py` / 根目录重复 `build_android_project.py` / 股票池旧 `P3_GRAIL_D` 残渣）。

## 二、全维度 6 年本地量化数据库与加速底座
- `market_data_vault.py`：V2.2 全维度 6 年本地量化库引擎——双轨 K 线(`kline_YYYY.parquet`)、三通道全行业财务基本面(`stock_fundamentals.parquet`)、半年精简指标分片(`indicators_YYYY_H1/H2.parquet` <25MB)、7 大指数、每日冰点宽度与交易日历；提供 `LocalMarketVault` 实现「历史本地直读 + 当天补差」。
- `.github/workflows/market_vault_sync.yml`：首次 6 年全量建库 + 交易日 15:35 自动增量保鲜 + 除权无损校准 + 发布至 GitHub Release `market-data-6y-vault`。

## 三、核心策略、看板、门禁与移动端
- `strategy_rules.json`：V48.0 全站唯一参数真源（SSOT）。
- `core_v98.py`：核心因果算子、300 日筹码峰、统一 3.8% 压力位、M1+ 情绪总闸与本地库直读通道。
- `laowang_engine.py`：分阶段明暗盘双轨去噪（T0 严卡 / T+1&T+2 水下浅绿洗盘 `>-4.5%` 豁免）与 15 分×3 分波段差分。
- `watch_dashboard.py`：36 线程纯三线直通选股、M1+ 情绪总闸、`promoted_2b` 晋级 2 板隔离、静态页直编与发布栏 TXT 排查报告生成。
- `dashboard_template.html`：V48.0 双排吸顶工具栏(`#v476StickyDualBar`)、持仓纪律栏(`#v476HoldDisciplineBar`)、2×2 四宫格、全天候昨选/今选硬物理隔离、右侧胶囊顶部「🏠 首页」键(`#rrHomeBtn`)、全窗独立 4 模式复制与 7 套高定主题。
- `hold_monitor.py`：PushPlus 微信 / 钉钉盘中 6 档水位、SW3 卖半、买点断电锁与 M1+ 总闸推送。
- `forward_tracker.py`：V48.0 三合一向前分账中心（实盘账本 / 战绩结算 / 5 日追踪）。
- `audit_ssot.py`：Gate-V48.0 十关全栈单一真源自动化门禁。
- `android_app/build_android_project.py`：v2.1.0 原生安卓 APK 构建器（唯一现役路径，相册换标 + Fold8 双屏 + SW3 后台守护）。
- `backtest_6y.py` / `quick_lab_6y.py`：6 年全主板本地 Parquet 秒级回测与 GitHub 全自动量化实验室引擎（19 秒 354 组盲测 + 自动输出高清资金曲线/盯市回撤/月度热力图 `docs/quick_lab_6y_chart.png`，全面替代 Colab）。

## 四、V4.3 极速双轨无人值守工作流（`.github/`）
- `system.yml`：自动拉取近 2 年本地库 → 过 Gate-V48.0 十关门禁 → 选股/保鲜 → `web_fuse_guard.py` 防炸保险丝 → 上线 Pages。
- `mobile_qa_guard.yml` + `mobile_qa_robot.py`：Playwright 390×844 手机竖屏全自动点击验收并截图发 Releases。
- `auto_brief_and_review.yml` + `auction_brief_0926.py` / `daily_review_1520.py`：交易日 09:26 纯竞价 M1+ 微信秒报 + 15:20 自动复盘记账 JSON。
- `quick_lab_6y.yml`：GitHub 全自动 6 年量化实验室（零手工直读 Release 6 年库、自动生成 TXT 战报与高清 4 联图、同步 Release 与 Pages 直链并推微信）。
- `notify_wechat.yml` + `notify_wechat.py`：全链路微信播报、APK 一键直链与失败步骤反查。
