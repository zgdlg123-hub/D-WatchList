# D-WatchList V48.0 × FlowRadar V2.0 极速双轨无人值守工程定位地图 (MAP.md)
> 架构版本：`V48.0_CLEAN_SLATE_M1_CHAMPION_SSOT`（方案A·M1+满火力总冠军）× `FlowRadar V2.0`（24步全栈收官版 `V2.0_STEP22_24_FINAL_RELEASE_COMPLETE`）｜ 纯三线（P1纯首板 / P2跳空强势 / P3起势）｜ 全维度6年本地量化数据库 V2.2

## 一、V48.0 核心策略与净仓重构定标
- **M1+ 科学情绪总闸 (`macro_gate_v48`)**：彻底废除大盘破 20 日线与涨家 `<35%` 普通冰点一刀切红锁及 P3 冰点休战锁；仅拦截「连续 3 日高潮接棒（6 年盲测 PF 0.42）」与「全市场跌停 `>=30` 家极端系统性股灾」，弱市分歧照常严选前排 09:25 水下低吸（6 年严苛双边滑点 `+492.9%` / MaxDD `-15.4%` / 6 年全红）。
- **零 K 共振死锁**：三线 `need_k` 全部清零（P1/P2/P3 单票达标即可直买），根治孤狼日被共振家数锁死空仓。
- **354 组盲测冠军参数**：P1（纯首板锁死、近套 `<=22%`、60 日涨 `<=35%`、配额 12、解除 60 日新高与 90 日涨停死锁）、P2（近套 `<=18%`、20 日均额 `>=8000万`、配额 12）、P3 起势（涨 `3.6%~8.8%`、换手 `2.5%~6.8%`、保留 `SCR>=14` 去死水护城河、20 日均额 `>=8000万`、废除均振 4% 与剔 `[攻]` 假门槛）。
- **单一因果压力位 & 净仓瘦身**：前后端统一 `3.8%` 结构压力位阈值并动态读取 `strategy_rules.json`；物理清除旧版冗余配置块、历史废件与重复 V1.0 雷达静态入口。

## 二、全维度 6 年本地量化数据库与日线轻锚底座
- `market_data_vault.py`：V2.2 全维度 6 年本地量化库引擎——双轨 K 线(`kline_YYYY.parquet`)、三通道全行业财务基本面(`stock_fundamentals.parquet`)、半年精简指标分片(`indicators_YYYY_H1/H2.parquet` <25MB)、7 大指数、每日冰点宽度与交易日历；提供 `LocalMarketVault` 实现「历史本地直读 + 当天补差」。
- `.github/workflows/market_vault_sync.yml`：首次 6 年全量建库 + 交易日 15:35 自动增量保鲜 + 除权无损校准 + 发布至 GitHub Release `market-data-6y-vault`（与云盘 `06_6年真实行情数据库` 双认证原子同步）。
- `docs/daily_anchor_lite.json`：由 `watch_dashboard.py` 直读本地库导出的 3196 只沪深主板非 ST 日线撑压轻锚点（`DWL_DAILY_ANCHOR_LITE_V1`，10 列元组 `[c, ma5, ma10, ma20, res, ov05, scr, amt20, g60, ind]`），供 `FlowRadar V2.0` 与 `StockDoctor` 本机 IndexedDB 秒级复用并支持字段契约自动巡检。

## 三、FlowRadar V2.0 沪深主板非 ST 主力意图实时雷达（第 1~24 步全栈架构）
- `docs/radar.html` + `radar_rules_v1.json`：独立零耦合纯主板非 ST（`600/601/603/605/000/001/002/003`）四源主动资金校准雷达：
  - **省电时钟与增量 DOM 底座（第 1~5 步）**：`09:15~11:30` / `13:00~15:00` 前台 4 秒轮询，休市/午休/周末/节假日/切后台自动休眠静音；IndexedDB 分钟流尾帧拼接 + `data-wf`/`data-hf`/`data-ob` 无闪烁局部刷新；东财 `push2` 四档挂单对账腾讯 `qt` 五档主动内外盘，封堵水下被动托单挨砸假流入与水上 6 大伪点火漏洞。
  - **四大主力猎手与三联分时空间尺（第 6~8 步）**：① `09:25~09:38` 竞价爆量越峰、② `09:30~09:45` 早盘急洗深V/放量秒拉、③ `09:45~14:45` 15m 推土机真吸/W 双底、④ `10:00~14:35` `>=25m` 窄箱锁筹倍量破顶；支持 7-Tab 防竞态联扫抽屉、ECharts 三联分时筹码空间尺图层、4 模战报导出与零 CDN 原生 2x 高清 Canvas 战报快照卡。
  - **四舱双向联动闭环（第 9-1~9-3 步）**：主驾驶舱（`dashboard_template.html` → `docs/index.html`）、筹码深诊（`docs/doctor.html`）、向前分账中心（`forward_tracker.py` + `docs/forward.html`）与 `FlowRadar V2.0` 共享 `DWL_FLOW_RADAR_HOLD_COST_V1`、`DWL_RADAR_LAST_FOCUS_CODE`、`DWL_FLOW_RADAR_CUSTOM_V1`、`DWL_V314_SOLD_TOMB` 与 7 套高定主题，支持 `?code=&cost=` 跨舱秒定位。
  - **微观算子、分级风控与盘后复盘（第 10~21 步）**：`09:20~09:25` 竞价撤单诱多照妖镜、4s/1m 连续大单脉冲簇、45s 节流东财板块温度计、炸板回封动能/烂板排雷状态机；L1/L2/L3 三级冷却与双调合成音播报、`09:25~10:30` 买点时钟锁联动、`14:35` 尾盘防偷袭、钉住置顶与 5 维排序；盘后四大猎手命中溢价自检卡、`daily_anchor_lite.json` × `data.json` 字段契约巡检、本机预警日志 5 日持久化回放、顶栏 `M1+` 情绪总闸实时联防。
  - **Fold8 双屏与安卓原生桥接（第 22~24 步）**：三星 Fold8 Ultra 折叠窄外屏（`<=430px` 横滑胶囊轨 + 池图快切悬浮钮）与展开内屏（`680~960px` 左池右图同屏双栏）触控精调；安卓 WebView `__dwlPageBackHandler` 逐级关窗返回键契约与 `AndroidBridge.saveBase64Image` 战报卡一键直存系统相册。

## 四、核心策略、看板、门禁与移动端模块
- `strategy_rules.json`：V48.0 全站唯一策略参数真源（SSOT）。
- `core_v98.py`：核心因果算子、300 日筹码峰、统一 3.8% 压力位、M1+ 情绪总闸与本地库直读通道。
- `laowang_engine.py`：分阶段明暗盘双轨去噪（T0 严卡 / T+1&T+2 水下浅绿洗盘 `>-4.5%` 豁免）与 15 分×3 分波段差分。
- `watch_dashboard.py`：36 线程纯三线直通选股、M1+ 情绪总闸、`promoted_2b` 晋级 2 板隔离、`daily_anchor_lite.json` 导出、静态页直编与 TXT 排查报告生成。
- `dashboard_template.html`：V48.0 主驾驶舱（双排吸顶栏 `#v476StickyDualBar`、持仓纪律栏 `#v476HoldDisciplineBar`、右侧悬浮胶囊 `#rrHomeBtn`/`#rrRadarBtn`、跨舱 `?code=` 返回高亮定位与 7 套高定主题）。
- `docs/doctor.html` + `doctor_rules_v1.json`：StockDoctor 300 日筹码深诊终端（五维百分制诊断、SW3 持仓纪律守护、与雷达双向成本锚同步）。
- `forward_tracker.py` + `docs/forward.html`：V48.0 三合一向前分账中心（实盘账本 / 4 窗口战绩结算 / 5 日滚动追踪，单票带成本直跳雷达与深诊）。
- `hold_monitor.py`：PushPlus 微信 / 钉钉盘中 6 档水位、SW3 卖半、买点断电锁与 M1+ 总闸推送。
- `audit_ssot.py`：Gate-V48.0 十关全栈单一真源自动化门禁。
- `android_app/build_android_project.py`：v2.1.0 原生安卓 APK 构建器（唯一现役路径，相册换标 + Fold8 双屏自适应 + 页面级返回键逐级关窗委托 + 高清战报直存相册 + SW3 后台守护）。
- `backtest_6y.py` / `quick_lab_6y.py`：6 年全主板本地 Parquet 秒级回测与 GitHub 全自动量化实验室引擎（19 秒 354 组盲测 + 自动输出高清 4 联图表 `docs/quick_lab_6y_chart.png`，全面替代 Colab）。

## 五、V4.5 极速双轨无人值守工作流（`.github/` × 云盘 `AI_Workspace`）
- `system.yml`：自动拉取近 2 年本地库 → 过 Gate-V48.0 十关门禁 → 选股/保鲜/导出日线轻锚 → `web_fuse_guard.py` 防炸保险丝 → 上线 Pages。
- `mobile_qa_guard.yml` + `mobile_qa_robot.py`：Playwright 手机竖屏（390×844 主驾驶舱 + FlowRadar Fold8 窄外屏 372×844 & 展开内屏 884×960 + 返回键/相册桥接自检）全自动验收并截图发 Releases。
- `auto_brief_and_review.yml` + `auction_brief_0926.py` / `daily_review_1520.py`：交易日 09:26 纯竞价 M1+ 微信秒报 + 15:20 自动复盘记账 JSON。
- `quick_lab_6y.yml`：GitHub 全自动 6 年量化实验室（零手工直读 Release 6 年库、自动生成 TXT 战报与高清 4 联图、同步 Release 与 Pages 直链并推微信）。
- `notify_wechat.yml` + `notify_wechat.py`：全链路微信播报（静默过滤 `skipped/neutral`）、APK 一键直链与失败步骤反查。

## V49.0 全站大融合 · 四页合一超级主驾驶舱架构纪要
- **主入口大一统 (`dashboard_template.html` -> `docs/index.html`)**：物理清除 2MB 旧版轮播台、底栏与 `#v473RightRail` 悬浮条，融合主驾驶舱、FlowRadar 分时四源暗盘、StockDoctor 300 日对数筹码峰（IndexedDB 260 日底仓秒切）与三合一向前分账账本于同一主界面。
- **前端 5 大底层逻辑护栏**：① 水下暗吸与深水撬板锁死 4 道防飞刀铁闸（近 60 日涨>=45% 或高位破位一票否决并标红警、近套<=16%&距首压>=6%、站稳 VWAP 且外盘>=52%&主动净买>0）；② 单实例交易时钟休眠调度器 + 修复 `buildPrecomputedCyqBase` 增量日切缓存；③ 3 秒腾讯 L1+东财四档 `Promise.all` 全并发 + 分时图 `Promise.any` 两阶段竞速；④ 盘中猎手 `6s` 快扫 + `15s` 精验 + `🟡蓄势预备哨` + PushPlus 微信合并直推；⑤ 全站统一单一 `0~100` 评分（硬雷自动熔断<=49）与 GitHub 三账本原子双向同步。
- **左右独立 4 模式复制与 2x Retina 截图中心 (`#shareExportModal`)**：左栏导出当前条件池全景汇总表长图/纯净极简名单，右栏导出焦点单股「总评 + 四要素尺 + 主走势 + 300日筹码峰」同屏战报图/极简名片图，完整支持 `window.AndroidBridge.saveBase64Image` 直存系统相册。
- **页内三合一账本抽屉与设置中心 + 轻量兼容跳转壳**：原 `forward.html` 完整内聚为 `#ledgerDrawerModal`（实盘永久账本改价/清测试单 + 昨选4时段与猎手溢价结算 + 精品股D1~D5追踪）；7 套高定主题与单文件原子升级导入收归 `#settingsToolboxModal`；`docs/radar.html`、`docs/doctor.html`、`docs/forward.html` 设为 0 秒无缝跳转兼容壳；安卓原生 APK `v2.3.0` 直连唯一新主页。
