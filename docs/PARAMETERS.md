# 参数说明（Parameters Reference）

本文逐项说明 `src/Inputs.mqh` 中的**全部 61 个输入参数**，分组与源码 `input group` 一致。默认值即当前源码默认值，也是 `presets/USDJPY_M1.set` 与 `presets/USDJPY_M5.set` 的取值（v1.11 的最小样本/试探仓参数见 §6）。

- "约束"一列来自主 EA 的 `ValidateInputs()`：不满足时 `OnInit` 打印 `SMC Trend EA: invalid inputs: ...` 并拒绝启动。
- 标记 **（当前实现默认，可在后续调整）** 的条目属于 `docs/STRATEGY_SPEC.md` §9 的设计假设，不是用户已确认的最终规则。
- 本 EA 没有杠杆输入；杠杆只影响保证金与强平，不改变按风险百分比的止损金额计算。

---

## 0. 点数（points）与点（pips）的换算

本 EA 中名称含 `Points` 的参数（`InpMaxSpreadPoints`、`InpSlFixedPoints`、`InpTpFixedPoints`、`InpSlippagePoints`）都是 **MT5 的 point**，等于 `_Point`，与经纪商报价小数位有关：

| 品种报价方式 | 示例 | 1 point | 1 pip |
|---|---|---|---|
| 5 位小数（5-digit） | EURUSD 1.23456 | 0.00001 | 10 points（0.00010） |
| 3 位小数（3-digit） | USDJPY 150.123 | 0.001 | 10 points（0.010） |
| 2 位小数 | XAUUSD 2400.50 | 0.01 | 1 point（1.0） |

因此对 **USDJPY（3 位小数报价）**：

- `1000 points = 1.000 价格单位 = 100 pips`
- `150 points = 0.150 价格单位 = 15 pips`（`InpSlFixedPoints` 默认值）
- `300 points = 0.300 价格单位 = 30 pips`（`InpTpFixedPoints` 默认值）
- `20 points = 0.020 价格单位 = 2 pips`（`InpMaxSpreadPoints` 与 `InpSlippagePoints` 默认值）

> 若经纪商对 USDJPY 报 2 位小数（如 150.12），上述参数含义随之变为 1 point = 0.01；请以自己终端的 `USDJPY` 报价位数核对，必要时把参数按比例换算。`SymbolInfoInteger(_Symbol, SYMBOL_DIGITS)` 可确认小数位。

---

## 1. Core: SuperTrend（核心：SuperTrend 方向）

| 参数 | 默认值 | 含义 | 约束 / 说明 |
|---|---|---|---|
| `InpStAtrPeriod` | `10` | SuperTrend 使用的 Wilder ATR 周期（在已收盘 K 线上计算） | 整数，≥ 1 |
| `InpStMultiplier` | `3.0` | SuperTrend 的 ATR 倍数（带宽 = 倍数 × ATR） | > 0 |
| `InpStPriceSource` | `ST_SOURCE_HL2`（`0`） | SuperTrend 的典型价格来源：`ST_SOURCE_HL2`=0 = (High+Low)/2；`ST_SOURCE_CLOSE`=1 = 收盘价 | 仅这两个枚举值 |
| `InpSignalHistoryBars` | `1000` | 每根新收盘 K 线上重算 SuperTrend 时回溯的已收盘 K 线数量 | 整数，≥ 1，且 ≥ `MinimumSignalBars()`（见 §11）；过小会导致历史状态不足则拒绝启动 |

## 2. Core: EMA Trend（核心：EMA 趋势对齐）

| 参数 | 默认值 | 含义 | 约束 / 说明 |
|---|---|---|---|
| `InpEmaFastPeriod` | `20` | 图表周期上的快线 EMA 周期（收盘价） | 整数，≥ 1 |
| `InpEmaSlowPeriod` | `50` | 图表周期上的慢线 EMA 周期（收盘价） | 整数，≥ 1，且必须 ≠ `InpEmaFastPeriod` |
| `InpRequireBothSlopes` | `true` | 是否同时要求两条 EMA 的斜率方向一致：快慢线同时上升才算多头趋势、同时下降才算空头趋势；`false` 时只要求价格相对排列（快线在慢线上方为多、下方为空） | 布尔；`true` 更严格、会减少信号 |

> 多头"趋势确立"要求 快线 > 慢线（且开启斜率时两条都上升）；空头对称。趋势转换中的模糊状态视为无趋势，不新开仓。

## 3. Entry and Exits（入场与出场）

| 参数 | 默认值 | 含义 | 约束 / 说明 |
|---|---|---|---|
| `InpAllowBuy` | `true` | 允许**新开**多单 | 布尔；`false` 时只禁止新多单，不影响多单的止盈/止损/反向信号平仓 |
| `InpAllowSell` | `true` | 允许**新开**空单 | 布尔；同上，不影响空单出场 |
| `InpEntryMode` | `ENTRY_FLIP_ONLY`（`0`） | 入场触发模式。`ENTRY_FLIP_ONLY`=0（**v1.0.0 默认**）：只在 SuperTrend 翻转、且所有启用过滤器通过的那一时刻入场，此后同一趋势内不再加仓；`ENTRY_SETUP_EDGE`=1（可选）：在"原始方向由非多转多/由非空转空"的边界入场，除首次翻转外，还允许在**同一趋势内经历不满足条件阶段后再次完全满足**时加仓（满额条件后的顺势加仓），直到达到持仓上限 | 仅这两个枚举值。默认改为 `ENTRY_FLIP_ONLY` 是因为旧默认 `ENTRY_SETUP_EDGE` 在 M1 上高频重复入场放大了亏损（见 `TEST_REPORT.md`）；加仓同样受 `InpMaxPositionsPerSymbol`、`InpMaxTotalLots`、日亏损阻断、点差、冷却与风控约束 |
| `InpExitOnEmaCross` | `false` | 可选退出：当 EMA 趋势转为与持仓相反的方向时，平掉自有对应持仓（多单在 EMA 转空时平，空单在 EMA 转多时平） | 布尔；默认关闭。开启后会在 SuperTrend 翻转之前更早离场，可能增加被"洗"出的次数 |
| `InpCooldownSeconds` | `0` | 两次新入场之间的最小秒数（0 = 关闭冷却） | 整数，≥ 0；冷却只限制新入场，不延迟 SL/TP 或退出 |

> 退出优先级高于入场：每根新 K 线先处理退出，再判断入场。`InpAllowBuy/InpAllowSell` 只限制开仓方向，不阻断退出。

## 4. Optional Filters（可选过滤器）

| 参数 | 默认值 | 含义 | 约束 / 说明 |
|---|---|---|---|
| `InpHtfMode` | `HTF_FILTER_OFF`（`0`） | 高周期 EMA 过滤：`HTF_FILTER_OFF`=0 关闭；`HTF_FILTER_EMA_TREND`=1 开启，要求高周期 EMA 趋势与入场方向一致 | 仅这两个枚举值 |
| `InpHtfTimeframe` | `PERIOD_H1` | 高周期时间框（仅 `InpHtfMode` 开启时生效） | `ENUM_TIMEFRAMES`；**必须严格大于当前图表周期**（`> _Period`），例如 M1/M5 图表可用 H1，但不能设 M1 |
| `InpHtfFastPeriod` | `50` | 高周期快线 EMA 周期 | 整数，≥ 1（开启 HTF 时校验） |
| `InpHtfSlowPeriod` | `200` | 高周期慢线 EMA 周期 | 整数，≥ 1，且 ≠ `InpHtfFastPeriod` |
| `InpUseSpreadFilter` | `true` | 是否启用点差过滤（当前 `(Ask − Bid) / _Point > InpMaxSpreadPoints` 时**仅阻止新入场**） | 布尔 |
| `InpMaxSpreadPoints` | `20` | 允许开新仓的最大点差（points） | 整数，≥ 0；USDJPY 下 20 points = 2.0 pips。点差过滤开启但此值为 0 时视为未启用。点差在每个下单时刻重新读取，不影响已有持仓的 SL/TP/退出 |

> 高周期 EMA 趋势按 H1 已收盘 K 线计算，且**始终**要求快慢线同时同向（两条都要求斜率），不额外增加开关。高周期数据未就绪时只阻止新入场，不阻止退出。

## 5. SMC Filter（EA 原生 SMC 过滤器，可选）

本组实现的是 EA 内置的"SMC Route A"过滤器，**不是** SMC Analytics MT5 指标——后者无缓冲区、无法被 EA 读取（见 [RESEARCH_NOTES.md](RESEARCH_NOTES.md)）。默认全部关闭；开启后为本 EA 自己的结构判断，不保证与指标的标签一致。**（当前实现默认：已实现为可选模块，默认关闭，可在后续调整）**

| 参数 | 默认值 | 含义 | 约束 / 说明 |
|---|---|---|---|
| `InpSmcMode` | `SMC_MODE_OFF`（`0`） | 模式：`OFF`=0 关闭；`BASIC`=1 仅主结构（swing）方向偏向 + 区间溢价/折价；`STRICT`=2 在 BASIC 基础上再要求订单块/公允价值缺口回踩 + 内部结构突破触发，且都须发生在最近若干根已收盘 K 线内 | 仅这 3 个枚举值 |
| `InpSmcSwingLookback` | `5` | 主结构（swing）枢轴强度：左右各 N 根确认一个 swing 高低点 | 整数，≥ 1（开启 SMC 时校验） |
| `InpSmcInternalLookback` | `2` | 内部结构枢轴强度：左右各 N 根确认内部高低点，用于 STRICT 的触发判断 | 整数，≥ 1 |
| `InpSmcRangeLookback` | `50` | 计算"溢价/折价（premium/discount）"区间所用的最近已收盘 K 线数量 | 整数，≥ 2 |
| `InpSmcZoneLookback` | `100` | STRICT 模式中向前搜索订单块 / FVG 区域的 K 线数量 | 整数，≥ 1 |
| `InpSmcRetestBars` | `5` | STRICT 模式中"最近 N 根已收盘 K 线内发生过区域回踩"的窗口 | 整数，≥ 1 |
| `InpSmcTriggerBars` | `5` | STRICT 模式中"最近 N 根已收盘 K 线内发生内部结构突破触发"的窗口 | 整数，≥ 1 |
| `InpSmcDisplacementAtr` | `1.0` | 生成订单块所需的位移（displacement）阈值，单位为 ATR 倍数 | > 0 |

> 当 SMC 为 `BASIC` 或 `STRICT` 时：多头只接受"主结构偏多 + 区间折价"的做多机会，空头对称；数据不足时拒绝新入场。`STRICT` 的细节定义见源码（`SmcFilter.mqh`）与策略说明；任何参数改动都要重新回测。

## 6. Risk and Position Limits（风险与持仓限制）

| 参数 | 默认值 | 含义 | 约束 / 说明 |
|---|---|---|---|
| `InpRiskMode` | `RISK_MODE_PERCENT_EQUITY`（`1`） | 手数计算模式：`RISK_MODE_FIXED_LOT`=0 固定手数；`RISK_MODE_PERCENT_EQUITY`=1 按账户权益百分比风险 | 仅这两个枚举值 |
| `InpRiskPercent` | `0.5` | 百分比模式下的**基础每笔风险**（账户权益的 %）；样本积累期（已平仓笔数 < `InpExpectancyMinSamples`）或无历史时按此基础风险执行；满样本且 `E>0` 时实际风险% = `InpRiskPercent × E[R]`；满样本且 `E≤0` 时正常仓位被阻断，仅按 `InpExpectancyProbeRiskPct` 开小仓试探。该笔在止损被触发时的计划亏损约等于 权益 × 实际风险%（最低手数保底时例外） | 实数，0 < 值 ≤ 100（百分比模式校验）；不包含点差、滑点、隔夜利息与手续费，实际亏损可能更大 |
| `InpUseExpectancySizing` | `true` | **v1.11 期望值自适应风险开关**。`E[R]` 取本 EA 全部已平仓交易的净 R 均值（`R = 平仓净盈亏含手续费/隔夜利息 ÷ 开仓时计划止损风险金额`），不设滚动窗口。未满 `InpExpectancyMinSamples` 笔时不闸门、不缩放（中性 1 倍基础风险）；满样本后 `E>0` 按 `E[R]` 缩放百分比风险模式的风险%，固定手数不放大；`E≤0` 时阻断正常开仓、仅允许小仓试探（见下两行）。实盘状态写入 `Common\Files\SMCTrend\expectancy_<login>_<symbol>_<magic>.dat`，重启延续；测试/优化模式从 n=0 开始 | 布尔 |
| `InpExpectancyMinSamples` | `15` | **v1.11 最小已平仓样本数**：已平仓交易笔数未达到该值前，`E[R]` 不触发禁开仓、不缩放风险，按 `InpRiskPercent` 基础风险交易；达到后才按 `E[R]` 进入 scaled 或 probe 模式 | 整数，0–100000；`0` 表示无最小样本（仅测试/研究用，会重现 v1.10 吸收态风险）。原“无最小样本”规则已废弃 |
| `InpExpectancyProbeRiskPct` | `0.10` | **v1.11 小仓试探风险**：满样本且 `E≤0` 时，每笔试探仓按该 % 净值计算手数（百分比模式；若高于基础 `InpRiskPercent` 则取基础风险；固定手数模式下试探仓同样按该百分比计算）；同一品种同时仅允许 1 笔试探仓。风险预算低于最小手数时允许按经纪商最小手数保底开仓，仍受总手数/持仓数与 35% 保证金上限约束，日志以实际手数与实际风险为准 | 实数，0 < 值 ≤ 100；试探仓是真实持仓，会触发止损/止盈并计入已平仓样本 |
| `InpMaxMarginUsagePct` | `35.0` | **v1.10 保证金占用上限**：本 EA（本 Magic、全部品种）已有持仓保证金 + 拟开仓保证金的 `OrderCalcMargin` 之和不得超过账户净值的该百分比；超过则按手数步长向下缩减，低于最小手数则拒绝新开仓 | 实数，`0`=关闭，`0 < 值 ≤ 100`；保证金占用以经纪商实时计算为准 |
| `InpFixedLots` | `0.10` | 固定手数模式下的手数（每笔） | 实数，> 0（固定手数模式校验）；仍会按最小/最大手数、步长、保证金与总手数上限检查 |
| `InpMaxTotalLots` | `0.0` | 本 EA 自有持仓（按 Magic，全部品种）合计最大手数；`0` = 不限制 | 实数，≥ 0。**（当前实现默认，可在后续调整）**：只统计本 EA 自己的持仓；非 0 时若剩余可加手数低于该品种最小手数则拒绝开仓，不会向上取整到最小手数 |
| `InpMaxPositionsPerSymbol` | `3` | 同一品种上本 EA 自有持仓的最大数量（每个 tick 方向计 1 个持仓） | 整数，1–100；默认 3。达到上限后不再开新仓，已有持仓继续按 SL/TP/退出规则管理 |
| `InpUseDailyLossLimit` | `true` | 是否启用日亏损保护 | 布尔 |
| `InpDailyLossLimitPct` | `15.0` | 日亏损限制百分比：基于**当日开始时的账户权益**（day-start equity，服务器时间）计算 | 实数，启用时 0 < 值 ≤ 100；默认 15% 是较宽的初始基线，**（当前实现默认，可在后续调整）**；prop firm 的日回撤规则通常更严格，按需下调 |
| `InpCloseOnDailyLoss` | `false` | 触发日亏损限制时是否**平掉本 EA 的全部自有持仓**（所有品种） | 布尔，默认关闭：仅阻止新开仓。仅当锁主（交易实例）时执行平仓；平仓本身不受日亏损阻断限制 |

> 日亏损基线与阻断逻辑详见 [RISK_NOTES.md](RISK_NOTES.md)。手数计算还会检查：最小/最大手数、手数步长、所需保证金不超过可用保证金（不足则按步长下调，低于最小手数则拒绝）。

## 7. Stop Loss and Take Profit（止损 / 止盈）

止损与止盈在下单时一次性附带在订单/持仓上（服务端 SL/TP），之后 EA **不会移动、修改或替换**它们；最终触发由经纪商服务器执行。

| 参数 | 默认值 | 含义 | 约束 / 说明 |
|---|---|---|---|
| `InpSlMode` | `SL_MODE_FIXED_POINTS`（`1`） | 止损模式：`SL_MODE_FIXED_POINTS`=1（**v1.0.0 默认**）按固定点数（默认 150 points）；`SL_MODE_ATR_MULTIPLIER`=0 按 ATR 倍数（可选） | 仅这两个枚举值；旧默认 ATR×1.5 在 USDJPY M1 上止损中位数仅约 3.3 pips，正常点差与噪声即可触发，见 `TEST_REPORT.md` |
| `InpSlAtrMultiplier` | `1.5` | ATR 模式止损距离 = 倍数 × 当前 ATR（SuperTrend 的 ATR 值，以价格计） | > 0（ATR 模式校验）；实际挂单距离还会被最小止损距离放大（见下） |
| `InpSlFixedPoints` | `150` | 固定点数模式止损距离（points） | 整数，> 0（固定模式校验）；USDJPY 3 位报价下 150 points = 15 pips = 0.150 |
| `InpTpMode` | `TP_MODE_RR_RATIO`（`0`） | 止盈模式：`TP_MODE_RR_RATIO`=0 按风险回报比；`TP_MODE_ATR_MULTIPLIER`=1 按 ATR 倍数；`TP_MODE_FIXED_POINTS`=2 按固定点数 | 仅这 3 个枚举值 |
| `InpTpRiskReward` | `2.0` | 风险回报比模式：止盈距离 = 最终止损距离 × 该值（例如 2.0 = 1:2） | > 0（RR 模式校验）；基于**最终（经最小距离放大后）的止损距离**计算 |
| `InpTpAtrMultiplier` | `3.0` | ATR 模式止盈距离 = 倍数 × ATR | > 0（ATR 模式校验） |
| `InpTpFixedPoints` | `300` | 固定点数模式止盈距离（points） | 整数，> 0（固定模式校验）；USDJPY 3 位报价下 300 points = 30 pips |

**最小止损距离与取整**：SL/TP 距离至少要大于 `(Ask − Bid) + stopsLevel × _Point + _Point`；若计算出的止损/止盈距离更小，会被放大到该最小距离（避免触发 `Invalid stops`），再按 `tickSize` 对齐并规范化到 `digits`。因此实际止损距离可能大于名义公式值。

## 8. Execution and Protection（执行与实例保护）

| 参数 | 默认值 | 含义 | 约束 / 说明 |
|---|---|---|---|
| `InpMagicNumber` | `20261228` | EA 的 Magic Number：用来识别"自己的持仓"与订单归属；EA 只统计、管理、平仓 `POSITION_MAGIC == InpMagicNumber` 的持仓 | 整数，> 0；同一账户若运行本 EA 的多个副本，**必须为每个副本设置不同的 Magic**，否则持仓归属会串 |
| `InpSlippagePoints` | `20` | 市价单允许的最大滑点/偏差（points） | 整数，≥ 0；USDJPY 下 20 points = 2 pips；滑点过大可能导致成交价偏离或重试 |
| `InpMaxRetries` | `3` | 下单遇到可重试错误（如重新报价、价格变化、超时）时的最大重试次数 | 整数，0–10；0 = 不重试 |
| `InpEnableChartLock` | `true` | 启用图表锁：同一账户、同一品种同时只允许一个"交易实例"（锁主）开仓/管理，其余图表实例为只读观察者 | 布尔；回测/优化模式下锁自动禁用（测试器视为锁主） |
| `InpLockTimeoutSeconds` | `15` | 锁的租约超时（秒）：锁主心跳超过该时间未刷新，锁可被其他实例接管 | 整数；启用锁时 ≥ 3；默认 15 秒。时间过短在网络/终端卡顿时可能造成接管抖动，过长则故障转移慢 |

> 锁的粒度是"账户 + 品种"而非整个账户：同一账户的多个不同品种可以在各自图表同时交易，各自持有自己的锁。**（当前实现默认，可在后续调整）**

## 9. Logging（日志）

| 参数 | 默认值 | 含义 | 约束 / 说明 |
|---|---|---|---|
| `InpEnableJournal` | `true` | 是否把日志同时写入公共文件目录的 CSV：`Common\Files\SMCTrend\`（每行 `server_time;level;module;message`） | 布尔；目录不可写时打印一次警告后继续运行，不影响交易。Experts 标签页日志始终打印 |
| `InpVerboseLog` | `false` | 是否输出更详细的每根 K 线信号诊断日志 | 布尔；排错时临时开启，长期开启会增加日志量与终端负担 |

---

## 10. USDJPY M1 / M5 起始参数建议

> 以下是 **v1.0.0 保守默认值（未经回测验证）**，不是经过验证的最优参数，也不代表任何收益预期。已执行的一次旧默认回测（EDGE + ATR×1.5）在 USDJPY M1 上 2,072 笔交易亏损 98.96%；据此默认已改为翻转模式 + 固定 150 points 止损，但新默认**尚未取得有效回测结果**。所有调参必须基于你所用经纪商的真实点差、佣金、隔夜利息与历史 tick 数据进行回测与样本外验证后再用于模拟盘；完整状态见 [TEST_REPORT.md](TEST_REPORT.md)。

**两个预设**：`presets/USDJPY_M1.set` 与 `presets/USDJPY_M5.set` 当前内容一致，均等于上表 v1.0.0 默认值（翻转入场 + 固定 150 points 止损，属保守默认、未经回测验证，仅供模拟测试起步）。在 EA 属性或策略测试器的 Inputs 页点 **加载（Load）** 选择即可；加载后仍应按自己的经纪商核对点差上限、风险与交易时段。

| 项目 | 起始建议（M1 与 M5 相同） | 说明 |
|---|---|---|
| SuperTrend | ATR `10`，倍数 `3.0`，价格源 `HL2` | 经典默认组合；倍数越大方向翻转越少 |
| EMA 趋势 | 快线 `20`，慢线 `50`，`InpRequireBothSlopes=true` | 更严格，过滤横盘噪声 |
| 入场模式 | `ENTRY_FLIP_ONLY` | 只在 SuperTrend 翻转并满足过滤器时入场，同趋势不加仓；如自行回测确认可再试 `ENTRY_SETUP_EDGE` 的延续加仓 |
| 允许方向 | 多、空均允许（`true`/`true`） | 若仅做单边可关闭另一方向，不影响退出 |
| 高周期过滤 | 起始关闭；若要启用，图表 M1/M5 可用 `PERIOD_H1`（50/200），`InpRequireBothSlopes` 恒为双线同向 | 开启后信号更少，回测确认后再用 |
| 点差过滤 | 开启，`20 points`（2.0 pips） | 低价差经纪商可保持或收紧；点差持续超过阈值的时段只会不新开仓 |
| SMC 过滤 | 起始关闭（`SMC_MODE_OFF`） | 先验证核心逻辑；熟悉后用 `BASIC`，`STRICT` 作为更严格实验项 |
| 风险/手数 | 百分比制，每笔 `0.5%` 权益；`InpMaxPositionsPerSymbol=3` | 翻转模式每次趋势仅 1 笔，单笔计划风险约权益 0.5%；仅改选 `ENTRY_SETUP_EDGE` 时同趋势最多累计 3 笔（约 1.5%，不含成本、受总手数/保证金限制） |
| 总手数上限 | `0.0`（不限） | 如需硬性上限，在经纪商最小手数以下注意"拒绝而非上取整"逻辑 |
| 日亏损 | 启用，`15%` 基线，`InpCloseOnDailyLoss=false` | 默认只阻断新开仓；更保守可下调到个位数百分比并考虑开启强平 |
| 冷却 | `0` 秒 | M1 可考虑回测验证 30–300 秒的冷却，但无保证 |
| 止损/止盈 | SL：固定 `150 points`（USDJPY 约 15 pips）；TP：RR `2.0`（约 300 points） | v1.0.0 默认；旧 ATR×1.5 在 M1 上止损过窄。可对比其他固定点数或 ATR 模式，但须先回测 |
| 执行 | Magic `20261228`，滑点 `20`，重试 `3` | 单独运行副本时改为唯一 Magic |
| 保护/日志 | 锁开启、超时 `15` 秒；日志开启、详细日志关闭 | 排错时可临时开详细日志 |

**M1 与 M5 的差异提示**：M1 噪声与交易频率更高，对点差/滑点、隔夜与手续费更敏感；M5 信号更少、单次持仓时间通常更长。以上起始值相同并不意味着两者表现相同；请分别回测并在 `.set` 中保存各自的经过验证的参数组合。

---

## 11. 参数依赖与启动校验速查

**最小历史 K 线数 `MinimumSignalBars()`**：

```
max(
  InpStAtrPeriod + 3,
  100,
  SMC 开启时：2 × InpSmcSwingLookback + 3,
              2 × InpSmcInternalLookback + 3,
              InpSmcRangeLookback + 2,
              InpSmcZoneLookback + 3
)
```

`InpSignalHistoryBars` 必须 ≥ 该值，否则启动失败；默认值 1000 在默认参数下（关闭 SMC 时只需 100）留有充足余量。

**条件校验项**（仅当对应模式启用时检查）：

- 高周期过滤开启：`InpHtfFastPeriod ≠ InpHtfSlowPeriod`，且都 ≥ 1，`InpHtfTimeframe > _Period`。
- SMC 开启：`InpSmcSwingLookback ≥ 1`、`InpSmcInternalLookback ≥ 1`、`InpSmcRangeLookback ≥ 2`、`InpSmcZoneLookback ≥ 1`、`InpSmcRetestBars ≥ 1`、`InpSmcTriggerBars ≥ 1`、`InpSmcDisplacementAtr > 0`。
- 百分比风险模式：`0 < InpRiskPercent ≤ 100`；固定手数模式：`InpFixedLots > 0`。
- `InpMaxMarginUsagePct ∈ [0, 100]`（0=关闭；负值或 >100 启动失败）。
- 日亏损启用：`0 < InpDailyLossLimitPct ≤ 100`。
- SL 为 ATR 模式：`InpSlAtrMultiplier > 0`；固定点数模式：`InpSlFixedPoints > 0`。
- TP 为 RR 模式：`InpTpRiskReward > 0`；ATR 模式：`InpTpAtrMultiplier > 0`；固定点数模式：`InpTpFixedPoints > 0`。
- 始终检查：`InpStAtrPeriod ≥ 1`、`InpStMultiplier > 0`、`InpSignalHistoryBars ≥ 1` 且 ≥ `MinimumSignalBars()`、`InpEmaFastPeriod/InpEmaSlowPeriod ≥ 1` 且不相等、`InpCooldownSeconds ≥ 0`、`InpMaxSpreadPoints ≥ 0`、`InpMaxTotalLots ≥ 0`、`InpMaxPositionsPerSymbol ∈ [1, 100]`、`InpMagicNumber > 0`、`InpSlippagePoints ≥ 0`、`InpMaxRetries ∈ [0, 10]`、启用锁时 `InpLockTimeoutSeconds ≥ 3`。

**模式间互斥**：`InpSlMode` 决定使用 `InpSlAtrMultiplier` 还是 `InpSlFixedPoints`；`InpTpMode` 决定使用 `InpTpRiskReward`、`InpTpAtrMultiplier` 或 `InpTpFixedPoints`；`InpRiskMode` 决定使用 `InpRiskPercent` 还是 `InpFixedLots`。未被当前模式选中的参数不会生效，但仍必须通过基本类型/枚举校验。

---

## 12. 变更参数的常规流程

1. 在策略测试器中修改并运行（Hedging 测试账户、真实点差/佣金/隔夜、至少覆盖不同波动阶段的样本）；
2. 记录样本内与样本外结果、最大回撤、交易次数、盈亏比、点差敏感度，确认不是过拟合；
3. 把确定的参数保存为 `.set`（与基线预设分开命名）；
4. 在模拟盘观察日志与行为（信号、持仓上限、日亏损阻断、锁）；
5. 实盘前再次阅读 [RISK_NOTES.md](RISK_NOTES.md) 与 README 的风险声明。任何参数改动都不构成收益保证。
