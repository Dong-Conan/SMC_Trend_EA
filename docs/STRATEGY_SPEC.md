# SMC Trend EA — 策略与系统规格书（v1.0 实现基线）

> 本文是实现与验收的唯一基线。任何与最初需求口头描述不一致之处，以用户 2026-12-28 确认项和本文“设计假设”章节为准，并必须在 README 中对用户可见。

## 1. 产品定位

- 平台：MetaTrader 5（MQL5），账户类型以 **Hedging（对冲）** 为目标；Netting 账户只允许单一净头寸，EA 自动退化为每品种 1 笔。
- 账户类型：对冲账户；只管理本 EA（同一 MagicNumber）的持仓，不干预同账户其他 EA 的订单。
- 首版默认图表：USDJPY M1、M5。指标参数不针对单一品种硬编码；M1/M5 通过预设文件和独立回测验证。
- 参考指标：MQL5 Market 上的 **SMC Analytics MT5**（Lim Wei Liang，v4.90）仅供图表人工对照。该指标仅用图形对象绘制、无指标缓冲区，作者明确表示不能链接到 EA，本 EA **不读取其对象、不依赖其文件、不复制其代码**。
- 本 EA 的 SMC 过滤是 **EA 自研的原生实现（Route A）**，采用与 SMC 方法一致的概念（大级别结构偏向、溢价/折价、订单块/公允价值缺口回踩、内部结构突破触发），但**不承诺与 SMC Analytics 的标注逐笔一致**。
- 语言：EA 参数名、日志、注释使用英文，文档以中文为主；源码 UTF-8 无 BOM 优先。

## 2. 数据与信号时点

- 所有信号只基于**已收盘 K 线**（当前图表 TF 的 shift 1 及更早）。形成中的 K 线不参与信号、不下单。
- `OnTick` 中每个新收盘 K 线只评估一次：`datetime closedTime = iTime(_Symbol, _Period, 1)`，与 `m_lastClosedBarTime` 不同才进入评估；`m_lastClosedBarTime` 仅在完整评估结束后更新。
- SuperTrend 计算：每根新收盘 K 线读取最近 `InpSignalHistoryBars`（默认 1000）根已收盘 K 线重新计算，避免维护增量状态带来的漂移。
- EMA / HTF EMA 使用 MT5 内置 `iMA(..., MODE_EMA, PRICE_CLOSE)` 句柄；`CopyBuffer(handle, 0, 1, 2, buf)` 取最近 2 根已收盘 bar。数据未就绪时跳过本次评估（不下单），不能把 0 当作有效值。

## 3. 指标定义

### 3.1 SuperTrend（EA 内置，标准 ATR 版本）

输入：`period`（默认 10）、`multiplier`（默认 3.0）、价格源 `HL2`（默认）或 `CLOSE`。

K 线数组按时间由旧到新（index 0 最旧，n-1 为最近已收盘 K 线）。

1. True Range：`TR[0] = high[0] - low[0]`；`i>0` 时 `TR[i] = max(high-low, |high-prevClose|, |low-prevClose|)`。
2. Wilder ATR：`i0 = period - 1`；`ATR[i0] = average(TR[0..i0])`；`i>i0` 时 `ATR[i] = (ATR[i-1]*(period-1) + TR[i]) / period`。
3. `src = HL2` 或 `close`；`basicUpper = src + multiplier*ATR`；`basicLower = src - multiplier*ATR`。
4. 在 `i0` 处：`dir[i0] = -1`（bearish），`finalUpper[i0] = basicUpper`，`finalLower[i0] = basicLower`，`line[i0] = finalUpper`。
5. `i > i0` 时：
   - `finalUpper = basicUpper`；若 `!(basicUpper < finalUpper[i-1] || close[i-1] > finalUpper[i-1])`，则 `finalUpper = finalUpper[i-1]`。
   - `finalLower = basicLower`；若 `!(basicLower > finalLower[i-1] || close[i-1] < finalLower[i-1])`，则 `finalLower = finalLower[i-1]`。
   - `dir = dir[i-1]`；若 `dir[i-1] == -1 && close[i] > finalUpper` 则 `dir = +1`；否则若 `dir[i-1] == +1 && close[i] < finalLower` 则 `dir = -1`。
   - `line = dir == +1 ? finalLower : finalUpper`。
6. 预热（`i < i0`）`dir=0`、`line=0`；`flipUp = (dir[last]==+1 && dir[last-1]==-1)`；`flipDown = (dir[last]==-1 && dir[last-1]==+1)`；最近两根中任一为预热则 `valid=false`。
7. 方向语义：`+1` = 多头（SuperTrend 线在价格下方），`-1` = 空头。

### 3.2 应用时间框架 EMA 趋势

- 快线 `InpEmaFastPeriod`（默认 20），慢线 `InpEmaSlowPeriod`（默认 50）；`fastNow/slowNow` 为 shift 1 值，`fastPrev/slowPrev` 为 shift 2 值。
- 多头趋势（bullish）：`fastNow > slowNow`，且当 `InpRequireBothSlopes=true` 时同时满足 `fastNow > fastPrev && slowNow > slowPrev`。
- 空头趋势（bearish）：`fastNow < slowNow`，且当 `InpRequireBothSlopes=true` 时同时满足 `fastNow < fastPrev && slowNow < slowPrev`。
- 两条均线方向不一致或斜率不满足时，`bullish=false, bearish=false`（无趋势/过渡态）。

### 3.3 可选 HTF EMA 过滤器

- `InpHtfMode = HTF_FILTER_OFF` 时不做过滤。
- `HTF_FILTER_EMA_TREND` 时在 `InpHtfTimeframe` 上建立快/慢两个 `iMA` 句柄（默认 H1 50/200），取 HTF 的 shift 1、2 值，判定规则同 3.2（始终要求斜率）。
- 仅当 HTF 趋势与交易方向一致才允许新开仓：多头要求 `htf.bullish`，空头要求 `htf.bearish`。
- 参数校验：启用时 `InpHtfTimeframe` 必须严格大于当前图表周期；HTF 数据未就绪时不允许新开仓。

### 3.4 点差过滤器

- 当前点差（点数）`spreadPoints = (Ask - Bid) / _Point`。
- `InpUseSpreadFilter=true` 且 `InpMaxSpreadPoints > 0` 时，若 `spreadPoints > InpMaxSpreadPoints` 则**禁止新开仓**（包括加仓），已有持仓的平仓/止损止盈不受影响。
- 点差检查在每次实际下单前用最新 tick 重新读取；不满足则跳过该次入场并记录原因。

### 3.5 原生 SMC 过滤器（可选；默认关闭）

> 仅使用 `rates[0..n-1]`（已收盘、由旧到新）和同长度 `atr[]`。纯函数、无对象读取、无外部指标依赖。

配置：`mode`、`swingLookback=5`、`internalLookback=2`、`rangeLookback=50`、`zoneLookback=100`、`retestBars=5`、`triggerBars=5`、`displacementAtr=1.0`。

1. **摆动点（分形）**：强度 `s`；下标 `k` 为摆动高点当且仅当 `high[k]` 严格大于左侧 `k-s..k-1` 所有高点，且大于等于右侧 `k+1..k+s` 所有高点；摆动低点对称（严格小于左侧、小于等于右侧）。只能使用已确认的摆动点（右侧 s 根已完成）。
2. **结构状态机（对给定 strength 分别计算 major=swingLookback、internal=internalLookback）**：
   - 按 K 线时间顺序 `k` 从 `s` 到 `n-1` 推进；在每次判断 bar k 前，把下标 `<= k-s` 的已确认摆动点纳入“最近有效 swing high / swing low”。
   - 若 `close[k] > 最近有效 swing high`：确认多头突破；若此前 bias==-1 → CHoCH(bull)，否则 → BOS(bull)；设置 bias=+1；该 swing high 作废（等待新的已确认摆动高点）。
   - 若 `close[k] < 最近有效 swing low`：确认空头突破；若此前 bias==+1 → CHoCH(bear)，否则 → BOS(bear)；设置 bias=-1；该 swing low 作废。
   - 未发生突破的 bar 沿用此前 bias。初始 bias=0。记录**最后一次突破的 bar 下标**与方向。
   - Major 结构最终 bias 即 `SmcState.bias`。Internal 结构取最后 `triggerBars` 根 bar 内是否有方向对应的内部突破：`bullInternalTrigger = (lastInternalBreakDir==+1 && lastInternalBreakIndex >= n-1-triggerBars)`，空头对称。
3. **溢价/折价**：取最近 `rangeLookback` 根 bar：`rangeHigh = max(high)`, `rangeLow = min(low)`, `equilibrium = (rangeHigh + rangeLow)/2`。`closeLast = close[n-1]`；`discount = closeLast < equilibrium`；`premium = closeLast > equilibrium`。
4. **区域（仅 strict 使用）**：
   - 扫描候选形成 bar 下标的窗口 `[n-1-zoneLookback, n-1]`。
   - 看涨 OB：`i` 为阴线（`close[i] < open[i]`），`i+1` 存在且 `close[i+1] > high[i]`，且 `close[i+1] - low[i] >= displacementAtr * atr[i+1]`；区域 `[low[i], high[i]]`，形成下标 `i+1`。
   - 看跌 OB：`i` 为阳线（`close[i] > open[i]`），`i+1` 存在且 `close[i+1] < low[i]`，且 `high[i] - close[i+1] >= displacementAtr * atr[i+1]`；区域 `[low[i], high[i]]`，形成下标 `i+1`。
   - 看涨 FVG：`j=i+1`，`low[j] > high[j-2]`；区域 `[high[j-2], low[j]]`，形成下标 `j`。
   - 看跌 FVG：`high[j] < low[j-2]`；区域 `[high[j], low[j-2]]`，形成下标 `j`。
   - 区域在形成后若任一 bar 收盘跌破看涨区域下沿（看跌：收盘升破区域上沿）则视为失效/已被穿越。
   - 回踩确认：在形成之后（或形成下一根起）的最近 `retestBars` 根 bar 内，存在 bar 的 `low <= zoneTop && high >= zoneBottom`（与区域有交集）；看涨还要求该 bar 收盘不低于区域下沿（未失效已由前条保证），且最后一根收盘不低于区域下沿。看跌对称。
   - `bullZoneRetest` = 至少一个有效看涨 OB 或 FVG 满足回踩；看跌对称。
5. **最终判定**：
   - `SMC_MODE_OFF`：`longAllowed=true, shortAllowed=true`。
   - `SMC_MODE_BASIC`：`longAllowed = (bias==+1 && discount)`；`shortAllowed = (bias==-1 && premium)`。
   - `SMC_MODE_STRICT`：`longAllowed = (bias==+1 && discount && bullZoneRetest && bullInternalTrigger)`；`shortAllowed = (bias==-1 && premium && bearZoneRetest && bearInternalTrigger)`。
   - 数据长度不足、无效值、任何数组越界风险 → 返回 `valid=false`，两种允许均为 false（拒绝新开仓）。
6. 实现必须对 `n` 较小、`zoneLookback/rangeLookback` 大于 n 等情况做边界裁剪，不得数组越界。

## 4. 入场状态机

每个新收盘 bar 计算：

```
emaLong   = ema.bullish
emaShort  = ema.bearish
htfLong   = (htfMode==OFF) || htf.bullish
htfShort  = (htfMode==OFF) || htf.bearish
smcLong   = (smcMode==OFF) || (smc.valid && smc.longAllowed)
smcShort  = (smcMode==OFF) || (smc.valid && smc.shortAllowed)

rawLong  = (st.dir==+1) && emaLong  && htfLong  && smcLong
rawShort = (st.dir==-1) && emaShort && htfShort && smcShort
```

点差过滤不进入 raw 状态，而是在实际下单前检查（避免状态被瞬时点差抖动锁死）。

- 第一次评估（EA 启动后的首个新收盘 bar）：只记录 `prevRawLong=rawLong, prevRawShort=rawShort`，**不交易**，防止挂上图表立即追单。
- `ENTRY_FLIP_ONLY`（v1.0.0 默认）：
  - `longTrigger = st.flipUp && emaLong && htfLong && smcLong`；
  - `shortTrigger = st.flipDown && emaShort && htfShort && smcShort`。
- `ENTRY_SETUP_EDGE`（可选，非默认）：
  - `longTrigger = rawLong && !prevRawLong`；
  - `shortTrigger = rawShort && !prevRawShort`。
  - 说明：首笔多单必然发生在 SuperTrend 上翻且 EMA/过滤条件满足时；若 SuperTrend 保持多头期间 EMA/过滤组合先失效后重新满足，会形成新的 `rawLong` 上升沿，作为趋势延续加仓信号，最多到 `InpMaxPositionsPerSymbol`。
- `InpAllowBuy/InpAllowSell` 仅限制**新开仓**，不限制平仓。
- 同 bar 先处理平仓/退出，再处理开仓；两方向 trigger 互斥（st.dir 唯一）。

## 5. 平仓与出场

在每次新收盘 K 线评估时，以及每次反向信号确认后，按以下规则管理**本 EA 在同一品种、同一 MagicNumber** 的持仓：

1. **SuperTrend 反向翻转**：`st.dir == -1` 时平掉本 EA 全部 BUY 持仓（若 `st.flipDown` 刚发生，即使 `InpAllowBuy=false` 或空头过滤器不满足也必须平）；`st.dir == +1` 时平掉全部 SELL 持仓。此规则同时覆盖 EA 重启后仍残留的逆向持仓。
2. **可选 EMA 反向**：`InpExitOnEmaCross=true` 时，若 `ema.bearish` 平掉全部 BUY，若 `ema.bullish` 平掉全部 SELL（无论是否允许新开仓）。默认关闭。
3. **反向信号开仓前**：确认本 EA 的逆向持仓已清零；若平仓重试后仍有残留，**不得**开立反向新仓，记录错误并在后续 bar 重试平仓。
4. **SL/TP**：每笔市价单同时附带服务端绝对 SL/TP；之后不主动移动、不修改（不做保本/移动止损/分批止盈）。SL/TP 由经纪商在价格触及时执行，不依赖 EA 在线。
5. **可选日亏损强平**：见 6.4；默认关闭，触发时平掉本 EA 全部持仓（所有品种）。
6. 日亏损限制触发后仍允许上述 1/2/3 的平仓（平仓永不因日亏损阻断）。

## 6. 仓位、风险与执行

### 6.1 手数

- 风险预算：`RISK_MODE_PERCENT_EQUITY` → `riskMoney = equity * InpRiskPercent / 100`；`RISK_MODE_FIXED_LOT` → 先取 `lots = NormalizeVolumeDown(InpFixedLots)`。
- 每手亏损（账户货币）：`lossPerLot = slDistance / tickSize * tickValue`（`SYMBOL_TRADE_TICK_SIZE`、`SYMBOL_TRADE_TICK_VALUE`）；`slDistance` 为最终归一化后的 SL 距离（价格）。
- 百分比模式：`rawLots = riskMoney / lossPerLot`；向下归整到 `SYMBOL_VOLUME_STEP`（`MathFloor(raw/step + 1e-9)*step`），不得向上取整超过风险预算。
- 归整后同时检查 `SYMBOL_VOLUME_MIN`、`SYMBOL_VOLUME_MAX`、`InpMaxTotalLots`（若 >0：`remaining = maxTotalLots - 本EA全账户当前总持仓量`，新 lots 不得超过 remaining；remaining < minLot 或新 lots < minLot 则拒绝，不凑整到 minLot 超出上限）。
- 保证金检查：用 `OrderCalcMargin(orderType, symbol, lots, entryPrice, margin)`；若 `margin > ACCOUNT_MARGIN_FREE`，按 volume step 逐步减少直到满足，少于 minLot 则拒绝。`freeMargin` 取 `AccountInfoDouble(ACCOUNT_MARGIN_FREE)`。
- 计算失败（tickSize/tickValue/equity/slDistance 无效）→ 拒绝开仓并记录原因。

### 6.2 止损与止盈

- SL 距离：`SL_MODE_ATR_MULTIPLIER` → `atr * InpSlAtrMultiplier`；`SL_MODE_FIXED_POINTS` → `InpSlFixedPoints * _Point`。
- TP 距离：`TP_MODE_RR_RATIO` → `finalSlDistance * InpTpRiskReward`；`TP_MODE_ATR_MULTIPLIER` → `atr * InpTpAtrMultiplier`；`TP_MODE_FIXED_POINTS` → `InpTpFixedPoints * _Point`。
- 最小距离：`minDist = (Ask-Bid) + stopsLevel*_Point + _Point`（`stopsLevel = SYMBOL_TRADE_STOPS_LEVEL`，无值视为 0）。SL 距离小于 `minDist` 时拉宽到 `minDist`；TP 同理。若 TP 为 RR 模式，TP 距离基于**拉宽后的最终 SL 距离**计算。
- 以当前市价估算入场：BUY 用 Ask，SELL 用 Bid；BUY：`sl = entry - slDist`, `tp = entry + tpDist`；SELL 反向。
- 价格按 `SYMBOL_TRADE_TICK_SIZE` 对齐并 `NormalizeDouble(..., _Digits)`；SL/TP 必须 >0；归一化后以实际价格距离作为最终 `slDistance/tpDistance` 返回。
- 手数计算使用最终 `slDistance`。

### 6.3 下单与重试

- 用 `CTrade`，Magic 为 `InpMagicNumber`，deviation 为 `InpSlippagePoints`，非异步模式，`SetTypeFillingBySymbol`。
- 每次开仓尝试实时读取最新 tick，用当前 Ask/Bid 与 `plan.slDistance/tpDistance` 重算绝对 SL/TP；校验后 `Buy(lots, symbol, 0, sl, tp, comment)` 或 `Sell(...)`。
- 成功：retcode ∈ {DONE, DONE_PARTIAL} 且 `ResultDeal()>0`；记录成交价、手数、SL/TP。
- 失败：记录 retcode/comment；仅对可重试错误（REQUOTE、PRICE_CHANGED、PRICE_OFF、TIMEOUT 等）最多重试 `InpMaxRetries` 次；仍失败则放弃本次入场，更新 `prevRaw*` 后等待下一次上升沿。
- 外部持仓保护：任何平仓/改单只对 `POSITION_MAGIC == InpMagicNumber` 的持仓操作；不得使用“平掉全部持仓”“按品种平所有单”之类不区分 Magic 的调用。
- 本 EA 不调用 `OrderSend` 修改他人持仓，不做网格/马丁/加倍。

### 6.4 日亏损限制

- 解释：`InpDailyLossLimitPct` 为**当日开始时账户权益**的单日最大回撤百分比；账户级共享（同一 login 的多个图表实例共用同一基线，通过终端 GlobalVariable 持久化）。
- 基线：`gvDayName = "SMCT_" + login + "_DAY"`（YYYYMMDD 整数）；`gvEqName = "SMCT_" + login + "_DAYEQ"`。新的一天（服务器时间 `TimeCurrent()` 日期变化）或首次运行（无记录）时设置 `baselineEquity = 当前 AccountInfoDouble(ACCOUNT_EQUITY)`。同一天重启 EA 读取已有基线，不清零。
- 占用率：`dailyLossPct = (baselineEquity - currentEquity) / baselineEquity * 100`；`currentEquity` 每个 tick 取最新账户权益。
- 当 `dailyLossPct >= InpDailyLossLimitPct` 时进入 `blocked`，**禁止所有新开仓**；只在 `blocked` 由 false→true 的那次记录日志并（若 `InpCloseOnDailyLoss=true`）平掉本 EA 全部持仓（遍历所有品种，仅本 Magic）。`blocked` 持续到服务器日期变化或终端全局变量被清除/EA 重启到新的一天。
- 若 `InpUseDailyLossLimit=false` 则不阻断；参数合法性：启用时 0 < 限制 ≤ 100。
- 状态按账户记录，但平仓动作由当前持有锁的实例执行；其他实例即使不是锁主，也依据共享基线阻止开仓。

### 6.5 多图表单实例锁（每品种）

- 目标：同一账户、同一品种，无论挂多少张图表/周期，只有一个实例可交易；不同品种可各自有一个交易实例（首版仅 USDJPY 时即全账户仅一个活跃实例）。
- 锁名：`"SMCT_" + login + "_LOCK_" + symbol`；`GV = lockName` 存 token（double），`lockName + "T"` 存到期时间（本地时间 `TimeLocal()` epoch 秒 + timeout）。
- `InpEnableChartLock=true` 时：`Init` 尝试抢占；非锁主每个 tick/OnTimer 检查并尝试在缺失或过期时抢占；锁主每 ≤1 秒续期心跳（`OnTimer` + 每次 `OnTick`）。
- 非锁主（observer）不得交易、不得平仓（除：日亏损强平？为简单与一致，非锁主不执行任何交易操作，只记录 observer 日志）；释放：`OnDeinit` 若仍为锁主删除自己的两个全局变量。
- 参数：`InpLockTimeoutSeconds` 默认 15，最小 3；心跳周期 1 秒（`EventSetTimer(1)`）。在 Strategy Tester/优化（`MQLInfoInteger(MQL_TESTER)` 为真）时强制禁用锁并视为锁主，避免回测相互干扰。
- 锁只防止重复下单/重复管理；不替代 MagicNumber 隔离。

## 7. 主流程（每个新收盘 bar）

1. 锁/心跳检查（非锁主仅记录并返回）。
2. 日亏损更新（每个 tick 也更新）；若 `justBreached && InpCloseOnDailyLoss`，执行全账户本 EA 持仓平仓（仅锁主）。
3. 取 `closedTime = iTime(_Symbol,_Period,1)`；未变化则返回。读取已收盘 rates（shift 1 起，数量取 `InpSignalHistoryBars`，并确保不超过 `iBars` 可用量）；不足最小长度（`max(atrPeriod+3, 100)` 且满足 SMC 所需）则记录并更新 `m_lastClosedBarTime` 后返回（避免每 tick 重试刷日志）。
4. 计算 SuperTrend（返回 `STResult` 及最后 bar ATR）；无效则返回。
5. 读取图表 EMA、HTF EMA（若启用）、SMC（若启用；无效则新开仓过滤为 false），计算 `rawLong/rawShort` 与 triggers。
6. 更新 `lastClosedBarTime` 后的处理顺序：
   a. 若 `st.dir==-1`：平本 EA 的 BUY；若 `st.dir==+1`：平本 EA 的 SELL；若 `InpExitOnEmaCross` 且 EMA 反向同向处理。
   b. 若 `longTrigger && InpAllowBuy`：检查日亏损 blocked、点差、冷却、持仓数上限（当前本品种本 EA 持仓数 < `InpMaxPositionsPerSymbol`）、无本 EA 逆向残留（有则先尝试平仓，仍失败则跳过）；计算 stops + lots；下单。若同 bar 也出现空头退出则顺序互斥，不冲突。
   c. 空头对称。
   d. 更新 `prevRawLong/prevRawShort = rawLong/rawShort`，`m_lastEntryTime` 等。
7. 任何异常/边界都必须记录明确原因并继续运行，不得崩溃。

## 8. 参数默认值摘要

见 `src/Inputs.mqh`。主要默认（v1.0.0）：ST 10 / 3.0 / HL2 / 1000；EMA 20/50 双边斜率；`InpEntryMode=ENTRY_FLIP_ONLY`（仅翻转、同趋势不加仓）；HTF 关闭；点差过滤开启 20 点；SMC 关闭（参数见 Inputs）；风险 0.5% 净值；固定手数 0.10（仅固定模式）；最大总手数 0（不限）；每品种最多 3 笔（翻转模式下每轮趋势实际 1 笔）；日亏损限制开启 15%（不强平）；SL 固定 150 points（ATR 1.5 为可选模式）；TP 1:2 RR；Magic 20261228；滑点 20 点；重试 3；锁开启 15 秒；日志开启。默认调整依据见 `TEST_REPORT.md`；该默认尚未完成回测验证。

## 9. 设计假设（需在 README 明示，后续可按用户反馈调整）

1. **v1.0.0 默认采用 `ENTRY_FLIP_ONLY`**：入场必须来自 SuperTrend 翻转 + EMA/可选过滤器满足，同一趋势内只开 1 笔、不加仓。`InpMaxPositionsPerSymbol=3` 仅作上限参数；若改选 `ENTRY_SETUP_EDGE`，首个入场来自 SuperTrend 翻转，后续同向加仓仅在全套过滤条件 `rawLong/rawShort` 出现新的 false→true 上升沿时发生，且受 3 笔上限约束。该默认调整源于旧默认回测的严重亏损，并非回测验证的最优值。
2. 日亏损以“当日开始权益”为基线、账户级共享；触发后默认只禁止新开仓，不强平（保留已有 SL/TP）；可切换强平。
3. “总仓位”`InpMaxTotalLots` 默认 0 表示不设额外总手数限制，后续可调；只统计本 EA（本 Magic）持仓，不含其他 EA。
4. HTF 过滤器采用双 EMA 趋势（默认 H1 50/200）；只支持 `PERIOD_*` 标准周期，要求 HTF > 图表周期。
5. SMC 为原生自研过滤，不读取 SMC Analytics MT5 指标；两者标注可能不同；默认关闭，需独立验证后才建议实盘使用。
6. 多图表锁按“账户+品种”，不是全账户单实例；同品种重复图表只会有一个活跃交易者，不同品种可并行。多品种共享日亏损基线和 Magic，但持仓上限按品种计（`ENTRY_SETUP_EDGE` 下加仓亦然）。
7. Netting 账户：每品种只有一个净持仓，加仓会合并净头寸；代码必须检测 `ACCOUNT_MARGIN_MODE != ACCOUNT_MARGIN_MODE_RETAIL_HEDGING` 并禁用加仓逻辑（仅首笔），避免超过每品种笔数上限而无法计数。
8. 不承诺盈利；任何实盘前必须完成编译、单元/静态测试与真实成本回测；若由于环境阻塞未能完成验证，交付文档中必须如实写明“未验证”。

## 10. 验收清单（v1 交付）

- [ ] MetaEditor 0 errors / 0 warnings（或列出实际警告），生成 .ex5。
- [ ] 纯逻辑测试通过：SuperTrend 方向翻转、EMA 过渡态、SMC 边界/信号、手数与 SL/TP 计算（MQL 脚本测试或等价 Python 参考 + 人工核对）。
- [ ] 参数校验覆盖非法组合（周期、HTF、RR、daily limit 等）。
- [ ] 源码审查：无全局平仓、无 `alert/confirm`（MQL 无此要求但不用弹窗）、无外部指标/对象依赖、仅本 Magic、平仓失败阻断反向开仓。
- [ ] 文档：README（中文功能纲要、特性、安装、参数、假设、风险声明）、参数/风险/回测说明、MQL5 调研结论（含来源）。
- [ ] 预设文件：USDJPY M1、USDJPY M5。
- [ ] GitHub 推送：若环境具备凭据则创建个人仓库并推送；若无法认证，本地 git 提交 + 提供 bundle/推送命令，不伪造已上传。
