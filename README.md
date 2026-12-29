# SMC Trend EA（MetaTrader 5 / MQL5）

> SMC Trend EA 是一个运行在 MetaTrader 5 上的自动交易程序（EA）：以 **SuperTrend 趋势方向 + EMA 趋势排列** 为主信号，可选叠加 **高时间框架（HTF）EMA**、**点差过滤** 与 **EA 原生 SMC 过滤**；按下单前风险预算计算手数，随单附带服务端止损/止盈，并在 SuperTrend 反向翻转（或可选 EMA 反向）时离场。

- 规格基线：[docs/STRATEGY_SPEC.md](docs/STRATEGY_SPEC.md)（实现与验收的唯一基线）
- 当前状态：**产品默认行为仍为 v1.11；研究版 v1.12 仅在 v1.11 上新增两个默认关闭的研究/日志开关（`InpAblationMode=0`、`InpQuietBarLog=false`），默认路径与 v1.11 一致，编译 0 errors / 0 warnings（`dist/SMC_Trend_EA.ex5`，142,596 bytes）。** v1.11 调整期望值自适应规则：前 15 笔已平仓交易只积累样本、不闸门不缩放；满 15 笔后 E>0 按 E[R] 缩放风险，E≤0 时禁止正常仓位但允许 1 笔小仓试探（默认 0.10% 净值、最低手数保底），以便样本继续积累并恢复。最新预设回测（2026.09.01–2026.12.20，Model 1，初始 1,000 USD）成交 1,151 笔，期末 899.23 USD（-10.08%），最大净值回撤 10.52%，盈利因子 0.68：规则可连续运行、不再出现吸收态，但策略仍为负期望，不可据此认为已盈利或直接用于真实资金。测试器杠杆参数已修正（旧 runner 写裸 `Leverage=1000` 被 MT5 忽略回退为 1:500），修复后 `p2a_leverage_probe` 真实 1:1000 复核为 1,151 笔、净 -100.84 USD、PF 0.68，与 P1 基线一致。
- P0 前置研究（2026-12-29，只读、未改 EA）：退出 MFE/MAE 与 SuperTrend 反转后的 5/15/30/60/120 分钟/持有到 TP-SL 反事实事件研究表明，全局延迟平仓均不显著，唯一较弱候选是“弱盈利仓位（MFE≤0.5R）有条件多持有一段时间”，尚需 P1 离线验证；详见 [docs/P0_EXIT_STUDY_REPORT.md](docs/P0_EXIT_STUDY_REPORT.md)。
- P1 预注册研究（2026-12-29，只读、未改 EA）：对弱盈利 ST_REVERSE 仓位检验“延迟 60 分钟”（B）与“延迟 60 分钟 + 成本感知保本守卫”（C）。两者均未通过锁定的 OOS 门槛（B：Δ净 +21.62 USD，但单笔 Δnet_R 95% CI 下界 -0.0062R；C：OOS Δ净 -0.85 USD）；按预注册判定不进入 P2、不改退出逻辑。详见 [docs/P1_EXIT_AB_REPORT.md](docs/P1_EXIT_AB_REPORT.md) 与 [docs/P1_PREREGISTRATION.md](docs/P1_PREREGISTRATION.md)。
- P2A 交易归因（2026-12-29，只读、未改 EA）：四个“每年新注入 1,000 USD”的独立年度回测（USDJPY M1，真实 1:1000，v1.11 默认参数，2023–2026）共 **14,382 笔**，**四年全部亏损**，合计净 -1,386.04 USD、PF 0.691；单笔净 R 均值 **-0.0991R**（95% CI [-0.1102R, -0.0874R]），显式成本 +0.0806R/笔、价格毛均值 -0.0185R；**没有任何事前分组通过正期望候选门槛**。详见 [docs/P2A_ATTRIBUTION_REPORT.md](docs/P2A_ATTRIBUTION_REPORT.md) 与 [docs/P2A_PREREGISTRATION.md](docs/P2A_PREREGISTRATION.md)。
- P2.5 SuperTrend 消融（2026-12-29，诊断性研究，未改默认交易行为）：6 个实验臂 × 6 个年度（2021–2026，每年独立 1,000 USD、真实杠杆 1:1000）共 **36 个有效运行、226,845 笔已平仓交易**，质量审计 792/792 项通过。**六个臂全部为负期望，没有任何臂通过预注册的 OOS 正期望门槛**；关闭 ST 反转出场（B vs A）的每笔差异不显著（OOS +0.0120R，95% CI [-0.0135R, +0.0378R]），ST 翻转 vs 纯 EMA 交叉（B−C）与 ST 方向过滤（D−C）均无显著增量；EMA 过滤只减少换手与亏损速度，不创造正优势；显式成本约 0.064–0.082R/笔，高于可见的毛优势。默认 EA 与预设保持不变（`InpAblationMode=0`）。详见 [docs/P2_5_ABLATION_REPORT.md](docs/P2_5_ABLATION_REPORT.md) 与 [docs/P2_5_ABLATION_PREREGISTRATION.md](docs/P2_5_ABLATION_PREREGISTRATION.md)。

---

## 1. 产品概述

| 项目 | 说明 |
|---|---|
| 平台 | MetaTrader 5（MQL5），目标账户类型为 **Hedging（对冲）**；Netting 账户自动退化为每品种 1 笔 |
| 首版默认图表 | USDJPY M1、USDJPY M5（指标参数不针对单一品种硬编码；M1/M5 通过预设文件与独立回测验证） |
| 决策时点 | 仅使用**已收盘 K 线**（当前图表周期 shift 1 及更早）；每个新收盘 K 线只评估一次，形成中的 K 线不参与信号与下单 |
| 持仓隔离 | 只管理本 EA、同一 `InpMagicNumber` 的持仓；不干预同账户其他 EA 或手动订单 |
| 风险模型 | 固定手数或净值百分比风险；**期望值自适应（默认开启，v1.11）**：`E[R]`=全部已平仓交易的净 R 均值；前 `InpExpectancyMinSamples=15` 笔已平仓样本内不闸门不缩放（按基础风险）；满 15 笔后 `E>0` 时风险%=基础风险% × `E[R]`，`E≤0` 时禁止正常规模开仓、仅允许小仓试探（默认 0.10% 净值、1 笔试探仓、最低手数保底）；本 EA 保证金占用不超过净值 35%；默认翻转模式每轮趋势 1 笔（上限参数 3 笔，仅 EDGE 模式可加仓）；日亏损熔断；无马丁、无网格、无加倍 |
| 依赖 | 仅使用 MT5 内置标准库 `<Trade\Trade.mqh>`；不读取 SMC Analytics MT5 或任何第三方指标的对象/文件/代码 |

---

## 2. 关键结论：SMC Analytics MT5 仅用于图表人工对照

调研日期：2026-12-28（完整来源与"事实 / 设计含义"区分见 [docs/RESEARCH_NOTES.md](docs/RESEARCH_NOTES.md)）。

- MQL5 Market 上的 **SMC Analytics MT5**（作者 Lim Wei Liang，v4.90，2026-11-25 更新，免费，评分 4.98）是一个**可视化技术分析指标**，不是 EA，也没有可供外部调用的信号接口。
- 作者在 2026-06-19 的评论中说明：该产品**仅用于可视化分析**，SMC 元素通过**图形对象**绘制，**没有指标缓冲区（indicator buffer）系统**，因此**不能被 EA 链接/调用**（原文见 [docs/RESEARCH_NOTES.md](docs/RESEARCH_NOTES.md)）。
- 据此，本 EA：
  - **不读取** SMC Analytics 的图形对象，**不依赖**其文件，**不复制**其代码；
  - 不通过 `iCustom` / `CopyBuffer` 读取任何第三方 SMC 指标；
  - 将 SMC 过滤实现为 **EA 原生过滤（"Route A"）**：使用与 SMC 方法论一致的概念（大级别结构偏向 BOS/CHoCH、溢价/折价、订单块/公允价值缺口回踩、内部结构突破触发），但**不保证与 SMC Analytics 的标注逐笔一致**；
  - SMC 过滤**默认关闭**，需独立验证后才建议实盘启用。
- 该指标可继续挂在图表上供人工对照；EA 不会删除或依赖其图表对象。

---

## 3. 功能特性与需求对照

| 需求 | 实现方式 | 关键参数（默认值） |
|---|---|---|
| SuperTrend 翻转 + EMA 趋势排列 | 内置标准 ATR 版本 SuperTrend（Wilder ATR，价格源 HL2 或 CLOSE）；图表周期 EMA 快/慢线排列，默认要求双线同向斜率 | `InpStAtrPeriod=10`、`InpStMultiplier=3.0`、`InpStPriceSource=ST_SOURCE_HL2`；`InpEmaFastPeriod=20`、`InpEmaSlowPeriod=50`、`InpRequireBothSlopes=true` |
| 可选高时间框架（HTF）EMA 过滤 | 默认关闭；启用后要求 HTF 双 EMA 趋势与开仓方向一致（始终要求双斜率）；HTF 必须严格高于图表周期，数据未就绪时不允许新开仓 | `InpHtfMode=HTF_FILTER_OFF`、`InpHtfTimeframe=PERIOD_H1`、`InpHtfFastPeriod=50`、`InpHtfSlowPeriod=200` |
| 可选点差过滤 | 默认开启；每次实际下单前用最新 tick 读取点差，超过阈值则跳过该次新开仓（含加仓）并记录原因；不影响平仓与已有 SL/TP | `InpUseSpreadFilter=true`、`InpMaxSpreadPoints=20` |
| 可选 SMC 过滤（EA 原生） | `OFF` / `BASIC`（大级别结构偏向 + 溢价/折价）/ `STRICT`（另加 OB/FVG 回踩 + 内部结构突破触发） | `InpSmcMode=SMC_MODE_OFF` 及 7 个 SMC 参数 |
| 可自定义止损/止盈 | SL：固定点数（v1.0.0 默认 150 points = USDJPY 15 pips）或 ATR 倍数；TP：按最终 SL 距离的盈亏比、ATR 倍数或固定点数；不足券商最小止损距离时自动拉宽 | `InpSlMode=SL_MODE_FIXED_POINTS`、`InpSlFixedPoints=150`、`InpSlAtrMultiplier=1.5`（ATR 模式备用）、`InpTpMode=TP_MODE_RR_RATIO`、`InpTpRiskReward=2.0` |
| 出场规则 | 服务端 SL/TP；SuperTrend 反向翻转平掉本 EA 逆向持仓；可选 EMA 反向交叉平仓；可选日亏损强平；不做保本、移动止损、分批止盈 | `InpExitOnEmaCross=false`、`InpCloseOnDailyLoss=false` |
| 允许做多 / 允许做空开关 | 分别限制新开多、新开空；**不限制平仓**（关闭某方向后仍会按规则平掉该方向已有持仓） | `InpAllowBuy=true`、`InpAllowSell=true` |
| 每品种最大持仓数（默认 3） | 按"品种 + 本 Magic"统计持仓笔数；Hedging 账户最多 `N` 笔；Netting 账户自动降为仅首笔 | `InpMaxPositionsPerSymbol=3` |
| 最大总手数 | 本 EA 全账户（所有品种、仅本 Magic）持仓总量上限；默认 0 表示不设额外总手数上限 | `InpMaxTotalLots=0.0` |
| 固定手数 / 百分比风险 | 百分比模式：手数 = 净值 × 风险% ÷ 每手止损亏损，向下归整到交易量步长；随后检查最小/最大手数、总手数上限与可用保证金 | `InpRiskMode=RISK_MODE_PERCENT_EQUITY`、`InpRiskPercent=0.5`、`InpFixedLots=0.10` |
| 日亏损保护 | 以服务器时间"当日开始权益"为基线、账户级共享；触发后禁止新开仓；可选强平本 EA 全部持仓 | `InpUseDailyLossLimit=true`、`InpDailyLossLimitPct=15.0`、`InpCloseOnDailyLoss=false` |
| 单实例保护 | 按"账户 + 品种"的 GlobalVariable 租约锁：同品种多张图表只有一个活跃交易者；回测/优化中自动禁用 | `InpEnableChartLock=true`、`InpLockTimeoutSeconds=15` |
| 持仓隔离与日志 | 平仓/统计仅针对 `POSITION_MAGIC == InpMagicNumber`；Experts 日志 + 可选 CSV 日志（`Common\Files\SMCTrend`） | `InpMagicNumber=20261228`、`InpEnableJournal=true`、`InpVerboseLog=false` |
| 执行保护 | 市价单随单附带绝对 SL/TP；可重试错误最多重试 `InpMaxRetries` 次；滑点上限 `InpSlippagePoints`；冷启动首个收盘 bar 只记录不交易 | `InpSlippagePoints=20`、`InpMaxRetries=3`、`InpCooldownSeconds=0` |

全部 61 个输入参数的逐项说明见 [docs/PARAMETERS.md](docs/PARAMETERS.md)。

---

## 4. 策略规则摘要

以下为规格要求的核心行为，细节以 [docs/STRATEGY_SPEC.md](docs/STRATEGY_SPEC.md) 为准。

### 4.1 信号时点与指标

- **只使用已收盘 K 线**：`OnTick` 中以 `iTime(_Symbol, _Period, 1)` 判断是否出现新的收盘 K 线，仅在变化时评估一次；形成中的 K 线不参与。
- **SuperTrend**（EA 内置，标准 ATR 版本）：Wilder ATR（`period` 默认 10），价格源 `HL2` 或 `CLOSE`，`basicUpper/Lower = src ± multiplier × ATR`，按标准规则锁定上下轨并判定方向翻转；`dir=+1` 多头、`-1` 空头。每根新收盘 K 线用最近 `InpSignalHistoryBars`（默认 1000）根已收盘 K 线**重新计算**，不维护增量状态，避免漂移。预热不足时无效、不评估。
- **EMA 趋势（图表周期）**：`fast/slow` 为 shift 1、shift 2 的 `iMA(..., MODE_EMA, PRICE_CLOSE)` 值。多头：快线 > 慢线且（`InpRequireBothSlopes=true` 时）两线同时上升；空头对称；否则为过渡态（既不多头也不空头）。数据未就绪时跳过本次评估，不把 0 当作有效值。
- **HTF EMA 过滤（可选）**：在 `InpHtfTimeframe` 上用快/慢 EMA 按同规则（始终要求斜率）判定，只有与交易方向一致才允许新开仓。
- **点差过滤（可选）**：点差 = `(Ask − Bid) / _Point`；超过 `InpMaxSpreadPoints` 只阻止新开仓，不进入信号状态机。
- **SMC 过滤（可选，默认关闭）**：
  - `BASIC`：大级别（swing）结构状态机给出 `bias`（+1 多 / −1 空）；最近 `rangeLookback` 根 K 线的中点（equilibrium）决定折价/溢价。多头需 `bias=+1` 且收盘处于折价区，空头需 `bias=−1` 且处于溢价区。
  - `STRICT`：在 `BASIC` 基础上，还要求最近 `retestBars` 根内存在有效看涨/看跌订单块（OB）或公允价值缺口（FVG）回踩确认，且最近 `triggerBars` 根内出现同向内部结构突破。
  - 数据不足、无效或越界风险时判定为无效，拒绝新开仓。
  - 摆动点只能使用已确认的摆动点（右侧 `s` 根已完成）；结构突破以收盘价判定；BOS 为同向延续突破，CHoCH 为相对此前偏向的反向突破。

### 4.2 入场状态机

每个新收盘 K 线计算：

```
rawLong  = (SuperTrend 方向 == +1) && EMA 多头 && HTF 允许多 && SMC 允许多
rawShort = (SuperTrend 方向 == -1) && EMA 空头 && HTF 允许空 && SMC 允许空
```

- **首次评估**（EA 启动后的首个新收盘 K 线）：只记录 `prevRawLong/prevRawShort`，**不交易**，避免挂上图表立即追单。
- **`ENTRY_FLIP_ONLY`（v1.0.0 默认）**：`longTrigger = flipUp && emaLong && htfLong && smcLong`，空头对称；只在 SuperTrend 翻转时入场，同一趋势内不加仓。该默认源于回测中 EDGE 模式在 M1 上高频重复入场放大亏损（见 TEST_REPORT）。
- **`ENTRY_SETUP_EDGE`（可选）**：`longTrigger = rawLong && !prevRawLong`，空头对称。
  - 首笔多单必然发生在 SuperTrend 上翻且 EMA/过滤条件满足时；
  - 若 SuperTrend 保持多头期间，EMA 与过滤条件的组合先失效后重新满足，会形成新的 `rawLong` 上升沿，作为**趋势延续加仓信号**，最多到 `InpMaxPositionsPerSymbol`。
- `InpAllowBuy / InpAllowSell` 只限制新开仓；两方向触发互斥（SuperTrend 方向唯一）。
- 下单前依次检查：日亏损阻断、点差过滤、冷却时间、每品种持仓数上限、本 EA 逆向残留是否清零、总手数上限、手数与保证金；任一不满足则跳过本次入场并记录原因。

### 4.3 出场规则

每个新收盘 K 线先处理平仓/退出，再处理开仓：

1. **SuperTrend 反向翻转**：`st.dir == -1` 时平掉本 EA 的全部 BUY 持仓；`st.dir == +1` 时平掉全部 SELL 持仓。即使 `InpAllowBuy/InpAllowSell=false` 或过滤器不满足也执行；同时覆盖 EA 重启后仍残留的逆向持仓。
2. **可选 EMA 反向**（`InpExitOnEmaCross=true`）：EMA 转空平全部 BUY，转多平全部 SELL。
3. **反向开仓前**：确认本 EA 逆向持仓已清零；平仓重试后仍有残留则**不得**开立反向新仓，记录错误并在后续 bar 重试平仓。
4. **SL/TP**：每笔市价单同时附带服务端绝对 SL/TP，之后**不移动、不修改**（无保本、移动止损、分批止盈）；由券商在价格触及时执行，不依赖 EA 在线。
5. **可选日亏损强平**（`InpCloseOnDailyLoss=true` 时）：触发时由锁主平掉本 EA 全部持仓（所有品种，仅本 Magic）。
6. 日亏损阻断期间，上述平仓永不被阻断。

---

## 5. 参数速查表

完整说明（含义、校验范围、调参建议、points 与 pips 换算）见 [docs/PARAMETERS.md](docs/PARAMETERS.md)。

| 参数 | 默认值 | 说明 |
|---|---|---|
| `InpStAtrPeriod` | 10 | SuperTrend ATR 周期 |
| `InpStMultiplier` | 3.0 | SuperTrend ATR 倍数 |
| `InpStPriceSource` | `ST_SOURCE_HL2` | SuperTrend 价格源（HL2 / CLOSE） |
| `InpSignalHistoryBars` | 1000 | 重算 SuperTrend 所用的已收盘 K 线根数 |
| `InpEmaFastPeriod` / `InpEmaSlowPeriod` | 20 / 50 | 图表周期 EMA 快/慢线周期 |
| `InpRequireBothSlopes` | true | 是否要求两条 EMA 同时上升/下降 |
| `InpAllowBuy` / `InpAllowSell` | true / true | 是否允许新开多 / 新开空 |
| `InpEntryMode` | `ENTRY_FLIP_ONLY` | 入场触发模式（默认仅翻转；可改 `ENTRY_SETUP_EDGE` 启用同趋势延续加仓，见 §7.1） |
| `InpExitOnEmaCross` | false | 是否在 EMA 反向时平仓 |
| `InpCooldownSeconds` | 0 | 两次新开仓的最小间隔秒数（0=关闭） |
| `InpHtfMode` | `HTF_FILTER_OFF` | HTF EMA 过滤开关 |
| `InpHtfTimeframe` | `PERIOD_H1` | HTF 周期（启用时必须大于图表周期） |
| `InpHtfFastPeriod` / `InpHtfSlowPeriod` | 50 / 200 | HTF 快/慢 EMA 周期 |
| `InpUseSpreadFilter` / `InpMaxSpreadPoints` | true / 20 | 点差过滤开关 / 最大允许点差（points） |
| `InpSmcMode` | `SMC_MODE_OFF` | 原生 SMC 过滤模式（OFF / BASIC / STRICT） |
| `InpRiskMode` | `RISK_MODE_PERCENT_EQUITY` | 手数模式（固定手数 / 净值百分比风险） |
| `InpRiskPercent` / `InpFixedLots` | 0.5 / 0.10 | 每笔风险百分比 / 固定手数 |
| `InpUseExpectancySizing` | true | 期望值自适应风险开关：前 `InpExpectancyMinSamples` 笔已平仓为样本积累期，不闸门不缩放；满样本后 `E>0` 按 `E[R]` 缩放百分比风险，`E≤0` 仅允许小仓试探；未满样本按基础风险 |
| `InpExpectancyMinSamples` | 15 | 最小已平仓样本数；未满时 `E[R]` 不闸门、不缩放，按基础风险交易（整数 0–100000；0 表示无最小样本，仅测试/研究用） |
| `InpExpectancyProbeRiskPct` | 0.10 | 满样本且 `E≤0` 时的小仓试探风险（% 净值）；每品种仅 1 笔试探仓；试探风险高于基础风险时取基础风险，预算不足最小手数时按最小手数保底（仍受总手数与 35% 保证金上限约束） |
| `InpMaxMarginUsagePct` | 35.0 | 本 EA 全部持仓的保证金占用上限（占净值 %）；0=关闭 |
| `InpMaxTotalLots` | 0.0 | 本 EA 全账户总手数上限（0=不限） |
| `InpMaxPositionsPerSymbol` | 3 | 每品种最大持仓笔数 |
| `InpUseDailyLossLimit` / `InpDailyLossLimitPct` | true / 15.0 | 日亏损保护开关 / 限制百分比（相对日初权益） |
| `InpCloseOnDailyLoss` | false | 触发日亏损限制时是否强平本 EA 持仓 |
| `InpSlMode` / `InpSlAtrMultiplier` / `InpSlFixedPoints` | 固定点数 / 1.5 / 150 | 止损模式与参数（默认固定 150 points；ATR 1.5 为可选模式） |
| `InpTpMode` / `InpTpRiskReward` / `InpTpAtrMultiplier` / `InpTpFixedPoints` | RR / 2.0 / 3.0 / 300 | 止盈模式与参数 |
| `InpMagicNumber` | 20261228 | Magic number（持仓归属） |
| `InpSlippagePoints` / `InpMaxRetries` | 20 / 3 | 最大滑点（points） / 最大重试次数 |
| `InpEnableChartLock` / `InpLockTimeoutSeconds` | true / 15 | 单实例锁开关 / 锁超时（秒） |
| `InpEnableJournal` / `InpVerboseLog` | true / false | CSV 日志开关 / 详细诊断日志 |

---

## 6. 安装与使用（简要）

完整步骤与排错见 [docs/INSTALL.md](docs/INSTALL.md)。

1. 将仓库 `src/` 下的**全部** `.mq5` / `.mqh` 文件复制到 MT5 数据目录的 `MQL5\Experts\SMC_Trend_EA\`（保持同目录结构）。
2. 在 MetaEditor 打开 `SMC_Trend_EA.mq5`，按 **F7** 编译，生成 `SMC_Trend_EA.ex5`（与源文件同目录）。
3. 回到 MT5，在"导航器（Navigator）→ 专家顾问（Expert Advisors）"右键刷新，确认出现 `SMC_Trend_EA`。
4. 打开 **USDJPY 的 M1 或 M5** 图表，将 EA 拖到图表上；在属性对话框勾选"允许算法交易（Allow Algo Trading）"。建议在"输入（Inputs）"页点"加载（Load）"选择 `presets/USDJPY_M1.set` 或 `presets/USDJPY_M5.set`（两份预设取值与源码 v1.0.0 保守默认值一致：翻转入场 + 固定 150 points 止损；仅供模拟测试起步，详见 [INSTALL.md §6](docs/INSTALL.md)）。
5. 打开终端工具栏的"算法交易（Algo Trading）"按钮；图表右上角出现 EA 图标且不是禁用状态即已加载。
6. 观察"专家（Experts）"日志；CSV 日志写入公共目录 `Common\Files\SMCTrend`（可通过"文件 → 打开数据文件夹 → 公共文件"定位）。
7. **不要**在已有其他 EA 的同一图表上追求"互不干扰"：本 EA 只管理本 Magic 的持仓，其他 EA 的订单不受影响；但若运行本 EA 的另一份副本，请给它设置**不同的 MagicNumber**。同一账户、同一品种只挂一张图表（锁会让多余实例成为只读观察者）。

> 编译与测试状态以 [docs/TEST_REPORT.md](docs/TEST_REPORT.md) 为准：v1.11 编译通过（0 errors / 0 warnings，最新重编译 140,092 bytes），信号参考测试 13 passed、SMC 参考测试 54 tests OK；USDJPY M1 最新预设回测（2026.09.01–2026.12.20，Model 1，初始 1,000 USD，默认参数）成交 1,151 笔，期末 899.23 USD（-10.08%），最大净值回撤 10.52%，盈利因子 0.68。测试器杠杆参数已修正，真实 1:1000 复核（`p2a_leverage_probe`）为 1,151 笔、净 -100.84 USD、PF 0.68。期望值自适应让亏损较无模块的 -32.88% 收窄，但结果仍为负期望，不宣称策略已通过回测或可用于实盘。

---

## 7. 设计假设（当前实现默认，可在后续调整）

以下 9 条与规格书 §9 一致（第 9 条为 v1.10 新增、v1.11 修订），属于**当前实现默认，可在后续调整**；任何与最初口头描述不一致之处，以这些假设与 [docs/STRATEGY_SPEC.md](docs/STRATEGY_SPEC.md) 为准。

1. **v1.0.0 默认采用 `ENTRY_FLIP_ONLY`**：入场必须来自 SuperTrend 翻转 + EMA/可选过滤器满足，每次翻转只进一笔，同一趋势内不加仓。`InpMaxPositionsPerSymbol=3` 保留为上限参数；只有改选 `ENTRY_SETUP_EDGE` 时才会在整套过滤条件 `rawLong/rawShort` 出现新的 false→true 上升沿时趋势延续加仓，且受 3 笔上限约束。该默认调整是基于 TEST_REPORT 中旧默认的亏损证据，并非已回测验证的最优值；离线近似模拟（TEST_REPORT §5）显示该新默认在 M1/M5 上仍为负期望，不应视为稳健默认。
2. **日亏损以"当日开始权益"为基线、账户级共享**：基线取服务器时间（`TimeCurrent()`）当日首次运行时的账户权益，同日重启从 `GlobalVariables` 读取同一基线、不清零；触发后默认**只禁止新开仓、不强平**（保留已有持仓的 SL/TP），可通过 `InpCloseOnDailyLoss=true` 切换为强平本 EA 全部持仓。其他 EA/手动交易的盈亏也会改变账户权益，因此会计入该基线计算。
3. **"总仓位"`InpMaxTotalLots` 默认 0 表示不设额外总手数限制**，后续可调；只统计本 EA（本 Magic）的持仓，不含其他 EA。
4. **HTF 过滤器采用双 EMA 趋势**（默认 H1 50/200，始终要求斜率）；只支持 `PERIOD_*` 标准周期，要求 HTF 严格大于图表周期。
5. **SMC 为 EA 原生自研过滤**，不读取 SMC Analytics MT5 指标；两者标注可能不同；默认关闭，需独立验证后才建议实盘使用。
6. **多图表锁按"账户 + 品种"，不是全账户单实例**：同品种重复图表只会有一个活跃交易者，不同品种可并行。在 `ENTRY_SETUP_EDGE` 下多品种共享日亏损基线和 Magic，但持仓上限按品种计。
7. **Netting 账户**：每品种只有一个净持仓，加仓会合并净头寸；代码检测到 `ACCOUNT_MARGIN_MODE != ACCOUNT_MARGIN_MODE_RETAIL_HEDGING` 时禁用加仓逻辑（仅首笔），避免超过每品种笔数上限而无法计数。
8. **不承诺盈利**：任何实盘前必须完成编译、单元/静态测试与真实成本回测；若因环境阻塞未能完成验证，交付文档会如实写明"未验证"。
9. **期望值自适应的规则（v1.11，已替代 v1.10 的“无最小样本 + E≤0 永久禁开仓”规则）**：`E[R]` 取全部已平仓交易的净 R 均值，`R = 净盈亏（含手续费/隔夜利息）/ 开仓时的实际计划止损风险金额`；不设滚动窗口。前 `InpExpectancyMinSamples`（默认 15）笔已平仓交易为样本积累期，不闸门不缩放；满 15 笔后，`E>0` 时百分比风险模式的风险% = `InpRiskPercent × E[R]`（上限保护 100%，再受 35% 保证金上限约束），固定手数模式不放大；`E≤0` 时阻断正常开仓，但允许“小仓试探”：使用 `InpExpectancyProbeRiskPct`（默认 0.10% 净值）按百分比模式计算手数、仅允许 1 笔本品种试探仓，百分比模式下试探风险不超过基础风险%。为避免小风险预算被最小手数卡死，期望值激活后若风险预算低于最小手数，允许以经纪商最小手数开仓（仍受总手数与 35% 保证金上限约束，日志以实际手数和实际风险为准）；因此 `E>0` 但数值极小时，实际风险可能高于公式目标（最小手数风险）。回测中规则在 warming_up/probe/scaled 间正常切换，能持续积累样本；但策略整体仍为负期望。实盘状态持久化到 Common 文件，重启延续。

---

## 8. 风险声明

> 本节为摘要，详细解释见 [docs/RISK_NOTES.md](docs/RISK_NOTES.md)。

- **不保证盈利**。本 EA 是规则执行工具，不是收益承诺；任何参数、回测或演示结果都不代表未来表现。趋势策略存在震荡市连续止损、回撤期与跳空风险。
- **先模拟盘**。上实盘前请先在模拟账户完成安装、观察信号与日志、核对参数，并用包含真实点差、佣金、隔夜利息的 tick 级数据回测。只投入可承受全部损失的资金。
- **自营 / Prop Firm 注意**：不同公司对"日回撤 / 最大回撤"的定义（日初余额 vs 日初权益 vs 日内高水位、是否含浮动盈亏/手续费/隔夜利息、重置时区）各不相同。本 EA 的日亏损保护是"服务器时间日初权益"口径的自有熔断器，**不保证与任何自营规则一致**；默认 15% 阈值对自营风控通常偏宽，请按所签规则自行调低 `InpDailyLossLimitPct` 或另设人工/平台风控，并遵守其自动交易、新闻交易与持仓时间规定。
- **杠杆**：账户杠杆 **1:1000** 为本项目确认的测试账户条件，EA 没有杠杆参数。杠杆只影响保证金占用与强平距离，不改变每笔风险预算公式，也不降低市场风险；高杠杆下重仓仍可能快速触发保证金追缴或强制平仓。
- **敞口**：默认每笔风险 0.5% 净值；翻转模式下每轮趋势最多 1 笔，单笔计划亏损约 0.5%（不含点差、滑点、佣金、隔夜利息，实际可能更大）。若改选 `ENTRY_SETUP_EDGE`，每品种最多 3 笔、三笔全部止损计划亏损约 1.5%；`InpMaxTotalLots=0` 时不设额外总手数上限。
- **无马丁、无网格、无加倍下注**；不设保本、移动止损、分批止盈。加仓只来自 `ENTRY_SETUP_EDGE` 的过滤条件重新对齐，不因浮亏而加仓。
- **在线依赖**：SL/TP 在券商服务器端，不依赖 EA 在线；但 SuperTrend/EMA 反向平仓、日亏损监控与新开仓都需要 EA 在线且终端有行情。EA 离线期间的跳空、滑点、流动性不足可能使成交价显著劣于预期。
- **成本未计入手数**：手数只按最终 SL 距离与 tick value 估算每手止损亏损，未包含点差、佣金与隔夜利息；低波动时点差过滤生效，但滑点与隔夜利息不可控。
- **账户类型**：目标为 Hedging 账户；Netting 账户功能退化（每品种仅 1 笔）；Netting 下同品种其他 EA 的持仓会合并为同一净头寸，Magic 隔离不成立。

---

## 9. 文档索引

| 文档 | 内容 |
|---|---|
| [docs/STRATEGY_SPEC.md](docs/STRATEGY_SPEC.md) | 策略与系统规格书（实现与验收的唯一基线） |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | 模块接口与分工（实现契约） |
| [docs/RESEARCH_NOTES.md](docs/RESEARCH_NOTES.md) | MQL5 调研笔记：SMC Analytics MT5 事实、来源与设计推论 |
| [docs/INSTALL.md](docs/INSTALL.md) | 安装、编译、挂载、预设加载与排错 |
| [docs/PARAMETERS.md](docs/PARAMETERS.md) | 全部输入参数手册与 USDJPY M1/M5 起步建议 |
| [docs/RISK_NOTES.md](docs/RISK_NOTES.md) | 风险、仓位、日亏损、执行与自营注意事项 |
| [docs/TEST_REPORT.md](docs/TEST_REPORT.md) | 编译、单元测试、USDJPY M1 基线回测结果、根因分析与未完成验证清单 |
| [docs/P0_EXIT_STUDY_REPORT.md](docs/P0_EXIT_STUDY_REPORT.md) | P0 前置研究：退出 MFE/MAE 与 SuperTrend 反转反事实分析（只读，未改交易逻辑） |
| [docs/P1_PREREGISTRATION.md](docs/P1_PREREGISTRATION.md) | P1 退出规则 A/B/C 预注册（运行前提交，锁定规则、样本外门槛与判定口径） |
| [docs/P1_EXIT_AB_REPORT.md](docs/P1_EXIT_AB_REPORT.md) | P1 研究报告：A/B/C 事件级对照结果与 OOS 门槛判定（只读，未改交易逻辑） |
| [docs/P2A_PREREGISTRATION.md](docs/P2A_PREREGISTRATION.md) | P2A 归因分析设计（运行前起草、未单独提交锁定；含执行后注记） |
| [docs/P2A_ATTRIBUTION_REPORT.md](docs/P2A_ATTRIBUTION_REPORT.md) | P2A 交易归因报告：2023–2026 四个年度独立回测、14,382 笔、成本拆解与候选筛选（只读，未改交易逻辑） |
| [docs/P2_5_ABLATION_PREREGISTRATION.md](docs/P2_5_ABLATION_PREREGISTRATION.md) | P2.5 SuperTrend 消融预注册（运行前提交，冻结六臂、OOS/复制期、统计方法与正期望门槛） |
| [docs/P2_5_ABLATION_REPORT.md](docs/P2_5_ABLATION_REPORT.md) | P2.5 消融实验报告：6 臂 × 6 年 36 个独立年度回测结果、预注册对比、质量审计与判定（诊断性，不改默认） |

---

## 10. 仓库结构

```
SMC_Trend_EA/
├─ src/        MQL5 源码：主 EA SMC_Trend_EA.mq5 与各模块头文件（.mqh）
├─ presets/    USDJPY M1 / M5 参数预设（.set，v1.11 默认：翻转 + 固定 150 points 止损 + 期望值自适应（最小样本 15、试探风险 0.10%）+ 35% 保证金上限）
├─ tests/      逻辑测试与参考实现
├─ tools/      构建/测试辅助工具
├─ research/   只读研究脚本与结果（P0 退出事件研究、P1 预注册 A/B/C 对照、P2A 交易归因、P2.5 ST 消融）
├─ docs/       规格、调研与用户文档
└─ dist/       编译输出（若已生成）
```

---

*本文档不构成投资建议。交易外汇与差价合约具有高风险，可能导致本金全部损失。*
