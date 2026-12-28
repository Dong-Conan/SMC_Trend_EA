# 风险管理模块实现说明（risk-dev）

本文件说明 `src/RiskManager.mqh` 与 `src/DailyLossGuard.mqh` 的实现细节、边界处理、示例与测试建议。实现基线为 `docs/STRATEGY_SPEC.md` §6.1/§6.2/§6.4 与 `docs/ARCHITECTURE.md` 的 `RiskManager.mqh` / `DailyLossGuard.mqh` API 契约（签名逐字一致）。

> **验证状态**：本环境没有可用的 MQL5 编译器，两个 `.mqh` **未经 MetaEditor build 6182/6410 实际编译**。公式已用 Python 参考脚本做数值核对（结果见下），但 MQL5 语法/编译仍需 lead 在可编译环境确认。

## 1. 文件与 API 确认

| 文件 | 内容 | include guard |
|---|---|---|
| `src/RiskManager.mqh` | `class CRiskManager`（仅包含 `Types.mqh`） | `SMCTREND_RISKMANAGER_MQH` |
| `src/DailyLossGuard.mqh` | `class CDailyLossGuard`（不引入任何自定义头文件） | `SMCTREND_DAILYLOSSGUARD_MQH` |

```mql5
// CRiskManager (all static)
static double NormalizeVolumeDown(const string symbol, double lots);
static bool ComputeStops(const string symbol, int direction, double entryPrice, double atr,
                         const ProtectionSpec &spec, double &sl, double &tp,
                         double &slDistance, double &tpDistance, string &reason);
static bool ComputeLots(const string symbol, int direction, double entryPrice, double slDistance,
                        double equity, double freeMargin, double remainingLotCapacity,
                        const SizingSpec &spec, double &lots, double &riskMoney, string &reason);

// CDailyLossGuard
CDailyLossGuard();
bool Init(long accountLogin);
bool Update(double equity, datetime serverTime, double limitPercent, bool enabled, bool &justBreached);
bool IsBlocked() const;
double BaselineEquity() const;
double CurrentDrawdownPct(double equity) const;
```

约定：

- `reason` 成功时为 `""`，失败时为短英文标识符（snake_case），不写长句、不依赖日志模块。
- 失败时输出参数全部置 `0.0`；只有成功路径才会写入结果。
- 未修改 `Types.mqh`、`Inputs.mqh` 或任何他人文件；现有 `ProtectionSpec` / `SizingSpec` 字段足够，无需变更结构。
- 不使用 `input`，不调用交易/下单函数，不读写文件；仅使用 MQL5 内置函数。

## 2. `CRiskManager::NormalizeVolumeDown`

```
step    = SymbolInfoDouble(symbol, SYMBOL_VOLUME_STEP)
volMin  = SymbolInfoDouble(symbol, SYMBOL_VOLUME_MIN)
volMax  = SymbolInfoDouble(symbol, SYMBOL_VOLUME_MAX)
steps   = floor(lots / step + 1e-9)          // 向下取整，绝不向上超风险
steps   = min(steps, floor(volMax / step + 1e-9))
volume  = NormalizeDouble(steps * step, 8)
若 volume < volMin - 1e-9 或 volume > volMax + 1e-9 -> 0.0
```

- 非法输入（空 symbol、非有限数、`lots<=0`、step/min/max 非正或非有限）返回 `0.0`。
- **不会**把低于最小手数的量“凑整”到 `SYMBOL_VOLUME_MIN`：`lots=0.099`、`step=0.01`、`min=0.10` 返回 `0.0`。
- 超过最大手数时截到最大手数网格（`75.0`、`max=50.0` → `50.0`）。
- `+1e-9` 仅用于抵消 `0.3/0.01=29.999999999999996` 这类二进制浮点噪声。

## 3. `CRiskManager::ComputeStops`（§6.2）

输入校验顺序：symbol 非空 → direction 只能 `SMCTREND_DIR_BUY(1)` / `SMCTREND_DIR_SELL(-1)` → `entryPrice` 有限 → `_Point>0` → `SYMBOL_TRADE_TICK_SIZE>0` → `SYMBOL_DIGITS` 在 0..8 → `SymbolInfoTick` 成功且 `ask>0, bid>0, ask>=bid`。

### 3.1 公式

```
spread     = tick.ask - tick.bid
stopsLevel = max(0, SYMBOL_TRADE_STOPS_LEVEL)         // 缺失/负值按 0
minDist    = spread + stopsLevel * _Point + _Point

entry      = (entryPrice > 0 ? entryPrice : (BUY ? tick.ask : tick.bid))
// 注意：spread / minDist 永远取最新 tick，即使传入了自定义 entryPrice

SL 原始距离:
  SL_MODE_ATR_MULTIPLIER : atr * spec.slAtrMultiplier      // atr>0, mult>0
  SL_MODE_FIXED_POINTS   : spec.slFixedPoints * _Point      // points>0
  slDist = max(slDist, minDist)

TP 原始距离:
  TP_MODE_RR_RATIO       : slDist * spec.tpRiskReward       // 使用拉宽后的最终 SL 距离
  TP_MODE_ATR_MULTIPLIER : atr * spec.tpAtrMultiplier
  TP_MODE_FIXED_POINTS   : spec.tpFixedPoints * _Point
  tpDist = max(tpDist, minDist)

BUY : rawSl = entry - slDist, rawTp = entry + tpDist
SELL: rawSl = entry + slDist, rawTp = entry - tpDist
```

### 3.2 tick 对齐策略（重要）

`SYMBOL_TRADE_TICK_SIZE` 对齐采用**远离入场价**的方向，再 `NormalizeDouble(price, symbolDigits)`：

| 方向 | SL 取整 | TP 取整 | 效果 |
|---|---|---|---|
| BUY | tick 网格向下取整（floor） | tick 网格向上取整（ceil） | SL 距离不缩小；TP 距离不缩小 |
| SELL | tick 网格向上取整（ceil） | tick 网格向下取整（floor） | SL 距离不缩小；TP 距离不缩小 |

- 网格取整带相对容差 `1e-9 * max(1, |price/tick|)`，避免 `149.969/0.001=149968.99999999997` 被 floor 成 `149.968`。
- 随后用最终价格重算实际距离：BUY `slDistance = entry - sl`、`tpDistance = tp - entry`；SELL `slDistance = sl - entry`、`tpDistance = entry - tp`。
- 对齐可能让 SL 距离比请求值多出不到 1 个 tick；**实际风险以返回的 `slDistance` 为准**，手数计算必须使用该返回值。
- `sl`、`tp` 任一 `<=0`、非有限，或最终 `slDistance/tpDistance <=0` 均返回 `false` + reason。

### 3.3 边界与失败原因

- `atr` 只在所选 SL/TP 模式需要时校验；例如 SL 固定点数 + TP 固定点数时，`atr<=0` 不影响计算。
- `stopsLevel` 为 0 时 `minDist = spread + _Point`，仍严格大于 0。
- 固定点数使用图表 `_Point`，价格位数使用 symbol 的 `SYMBOL_DIGITS`（与规格一致；正常使用时 symbol 即图表品种）。
- RR 模式下 TP 基于拉宽后的 SL 距离：若 SL 被 `minDist` 拉宽，TP 也随最终 SL 距离同步放大。
- 所有乘加结果用 `MathIsValidNumber` 防溢出/NaN/Inf；所有除法前检查分母 > 0。
- 失败原因标识符：`empty_symbol`, `invalid_direction`, `invalid_entry_price`, `invalid_point`, `invalid_tick_size`, `invalid_digits`, `tick_unavailable`, `invalid_tick`, `invalid_min_distance`, `invalid_atr_sl`, `invalid_sl_points`, `invalid_sl_mode`, `invalid_sl_distance`, `invalid_tp_rr`, `invalid_atr_tp`, `invalid_tp_points`, `invalid_tp_mode`, `invalid_tp_distance`, `sl_non_positive`, `tp_non_positive`, `non_positive_sl`, `non_positive_tp`, `invalid_final_sl_distance`, `invalid_final_tp_distance`。

## 4. `CRiskManager::ComputeLots`（§6.1）

### 4.1 公式

```
orderType  = BUY ? ORDER_TYPE_BUY : ORDER_TYPE_SELL
lossPerLot = slDistance / tickSize * tickValue        // SYMBOL_TRADE_TICK_SIZE / SYMBOL_TRADE_TICK_VALUE

百分比模式:
  riskBudget = equity * spec.riskPercent / 100
  rawLots    = riskBudget / lossPerLot
  candidateSteps = floor(rawLots / step + 1e-9)
固定手数模式:
  normalizedFixed = NormalizeVolumeDown(symbol, spec.fixedLots)   // 已按 max 截断
  candidateSteps  = floor(normalizedFixed / step + 1e-9)

minSteps = max(1, ceil(volMin / step - 1e-9))
maxSteps = floor(volMax / step + 1e-9)
capSteps = maxSteps
若 remainingLotCapacity >= 0:
    remainingSteps = floor(remainingLotCapacity / step + 1e-9)
    若 remainingSteps < minSteps -> false("exceeds_lot_capacity")
    capSteps = min(capSteps, remainingSteps)

candidateSteps = min(candidateSteps, capSteps)
若 candidateSteps < minSteps -> false("below_min_lot")
```

- `remainingLotCapacity < 0` 表示**无总手数上限**；`>=0` 时先向下对齐到 `SYMBOL_VOLUME_STEP`，再作为上限。若剩余容量连最小手数都不够（如 `remaining=0.05, minLot=0.10`），直接拒绝，不会凑整到 minLot 超出上限。
- 固定手数超过剩余容量但剩余容量 `>= minLot` 时，把候选手数降到 `capSteps`（不超过上限），随后仍做最小手数检查。
- `SizingSpec.maxTotalLots` 与 `SizingSpec.maxPositions` **不在本函数内使用**：调用方负责计算 `remainingLotCapacity = (maxTotalLots>0 ? maxTotalLots - 本EA全账户持仓量 : -1)`；本函数只认参数 `remainingLotCapacity`，避免重复扣减或混淆语义。
- 未知 `riskMode` 拒绝（`invalid_risk_mode`）；百分比模式要求 `riskPercent>0` 有限；固定模式要求 `fixedLots>0` 有限且归一化后不为 0。

### 4.2 保证金检查

```
while(candidateSteps >= minSteps):
    testLots = NormalizeDouble(candidateSteps * step, 8)
    if(!OrderCalcMargin(orderType, symbol, testLots, entryPrice, margin)) -> false("margin_calc_failed")
    if(margin 非法或 <0)                                                   -> false("invalid_margin")
    if(margin <= freeMargin) -> 接受 testLots
    candidateSteps -= 1   // 每次减少一个 volume step
若降到 minSteps 仍不满足 -> false("insufficient_free_margin")
```

- 用整数步数（double 存的整数值）递减，避免反复 `lots -= step` 的浮点漂移和死循环。
- `freeMargin` 必须有限且 `>=0`；`equity` 必须有限且 `>0`；`entryPrice`、`slDistance` 必须有限且 `>0`。
- 循环上限由 `maxSteps`（且代码拒绝超过 `1e12` 步的异常品种参数）约束，保证终止。
- 成功时 `riskMoney = lossPerLot * finalLots`（实际风险，可能小于预算；固定手数模式同样返回实际风险金额），`lots = finalLots`。
- 保证金不足导致手数减少后，`riskMoney` 按最终手数重算；不会保留预算金额。
- 失败原因标识符：`empty_symbol`, `invalid_direction`, `invalid_entry_price`, `invalid_sl_distance`, `invalid_equity`, `invalid_free_margin`, `invalid_lot_capacity`, `invalid_volume_limits`, `invalid_tick_data`, `invalid_loss_per_lot`, `invalid_risk_percent`, `invalid_risk_budget`, `invalid_raw_lots`, `invalid_risk_mode`, `invalid_fixed_lots`, `fixed_lots_below_min`, `exceeds_lot_capacity`, `below_min_lot`, `invalid_lots`, `margin_calc_failed`, `invalid_margin`, `insufficient_free_margin`, `invalid_risk_money`。

## 5. `CDailyLossGuard`（§6.4）

### 5.1 状态与持久化

- 成员：`m_login`, `m_initialized`, `m_blocked`, `m_dayKey`(int YYYYMMDD), `m_baseline`, `m_dayName`, `m_eqName`；构造函数全部清零、`m_blocked=false`。
- `Init(login)`：要求 `login > 0`，否则返回 `false` 且保持未初始化；成功后设置：
  - `m_dayName = "SMCT_" + IntegerToString(login) + "_DAY"`（double 存整数 YYYYMMDD）
  - `m_eqName  = "SMCT_" + IntegerToString(login) + "_DAYEQ"`（double 存基线权益）
- `Update(equity, serverTime, limitPercent, enabled, justBreached)`：
  1. 非有限/`<=0` 的 equity、`serverTime<=0`、`TimeToStruct` 失败或日期字段非法 → 不修改状态，`justBreached=false`，返回当前 `m_blocked`。
  2. 用 `MqlDateTime` + `TimeToStruct` 得到 `todayKey = year*10000 + mon*100 + day`（服务器日期）。
  3. 读取 GV：
     - `storedDayOk`：`_DAY` 存在、有限且 `== todayKey`；
     - `storedEqOk`：`_DAYEQ` 存在、有限且 `>0`。
  4. 若 `storedDayOk && storedEqOk`：采用 `m_baseline = storedEq`、`m_dayKey = todayKey`（同日重启/其他图表已滚动到当天 → 复用共享基线）。
  5. 否则：
     - 若本实例内存中还没有今天的基线（`m_dayKey != todayKey` 或基线无效），设置 `m_baseline = equity`、`m_dayKey = todayKey`；
     - 若内存中已有今天基线（例如上次 GV 写入失败），**保留内存基线**并重试写入，避免在回撤过程中因 GV 缺失每个 tick 重置基线；
     - 写入顺序固定为 **先 `_DAYEQ`，后 `_DAY`**；只有 EQ 已就绪（已存在且相等，或本次写入成功）才写 DAY。这样两次写入之间崩溃也不会出现“今天是新日期但 EQ 还是昨天基线”的错配。写入失败不抛出、不影响本实例内存基线，下一次 `Update` 自动重试。
  6. `drawdownPct = (m_baseline - equity) / m_baseline * 100`（净值高于基线时为负）。
  7. `nowBlocked = enabled && isFinite(limitPercent) && limitPercent>0 && drawdownPct >= limitPercent`（`>=`，恰好触及阈值即阻断）。
  8. `justBreached = nowBlocked && !m_blocked`；`m_blocked = nowBlocked`；返回 `m_blocked`。
- `IsBlocked()` 返回 `m_blocked`；`BaselineEquity()` 返回 `m_baseline`（初始化前为 0）。
- `CurrentDrawdownPct(equity)` 只读计算：基线无效或 equity 非法返回 `0.0`，否则返回上述公式结果（可为负）。`const` 方法不读写 GV、不改变状态。
- `enabled=false`、`limitPercent<=0` 或 `limitPercent` 非有限：`nowBlocked=false` → `m_blocked` 被重置为 `false`、`justBreached=false`；之后重新满足条件会再次产生一次 false→true 的 `justBreached`。
- 新的一天：`m_dayKey` 变化，且旧 `_DAY != todayKey`，按“新的一天”以当前 `equity` 建立基线；其它同日图表若已先写入，则采用其已持久化基线。

### 5.2 边界说明

- **GV 被外部清除**：运行中的实例若内存已有今日基线，会用内存基线重新写回 GV（保持阻断，避免写入失败导致反复重置）；清除后重启 EA（新实例内存为空）则按“无记录”以当前权益重新建基线。
- **多图表同账户**：基线经 `SMCT_<login>_DAY*` 共享；日切换瞬间多个实例的“读旧日→写 EQ→写 DAY”不是原子事务，极小时序窗口内后写者可能覆盖基线，之后各实例会读取到同一个持久化值。属可接受且已记录的竞态。
- **不做平仓**：本模块只给出 `blocked` / `justBreached`；`InpCloseOnDailyLoss` 的强平由主 EA 在锁主实例上执行。
- `Update` 不打印日志；由主 EA 在 `justBreached` 时记录。

## 6. 数值示例（USDJPY 风格：digits=3，_Point=tickSize=0.001）

假设：`bid=150.000`, `ask=150.012`（点差 12 点），`stopsLevel=30`（0.030），`tpMode=RR(2.0)`，`slMode=ATR×1.5`。
`minDist = 0.012 + 30×0.001 + 0.001 = 0.043`。

| 情形 | entry | ATR | SL 原始距离 | 最终 sl | 最终 tp | 返回 slDistance / tpDistance |
|---|---|---|---|---|---|---|
| BUY，ATR=0.120 | 150.012 (ask) | 0.120 | 0.180 ≥ 0.043 | 149.832 | 150.372 | 0.180 / 0.360 |
| SELL，ATR=0.120 | 150.000 (bid) | 0.120 | 0.180 ≥ 0.043 | 150.180 | 149.640 | 0.180 / 0.360 |
| BUY，ATR=0.020（触发拉宽） | 150.012 (ask) | 0.020 | 0.030 → 拉宽到 0.043 | 149.969 | 150.098 | 0.043 / 0.086 |

第三行说明 RR 的 TP 基于**拉宽后**的 SL 距离：`0.043 × 2 = 0.086`（而不是 `0.030 × 2 = 0.060`）。

手数示例（接第三行，`slDistance=0.043`；假设 `tickValue=0.67 USD`，账户权益 `10,000 USD`，风险 `0.5%`，`step=min=0.01`，`max=50`）：

```
riskBudget = 10000 × 0.5 / 100 = 50 USD
lossPerLot = 0.043 / 0.001 × 0.67 = 28.81 USD / lot
rawLots    = 50 / 28.81 = 1.7355...  -> floor -> 1.73 lots
riskMoney  = 28.81 × 1.73 = 49.8413 USD
```

- 若 `remainingLotCapacity = 1.00` → 最终 `1.00 lots`，`riskMoney = 28.81 USD`。
- 若 `remainingLotCapacity = 0.05`（min=0.10 时）→ 拒绝 `exceeds_lot_capacity`。
- 保证金检查假设每手占用保证金 1,000 USD：`freeMargin=1000` 时从 1.73 逐 step 降到 1.00 才满足；`freeMargin=9` 时连 0.01 手（保证金 10）都不够 → 拒绝 `insufficient_free_margin`。
- 固定手数 `0.10`（`step=0.01, min=0.01`）、`remaining=0.05` → 降到 `0.05 lots`；若 `min=0.10` 则 `remaining=0.05 < min` → 拒绝 `exceeds_lot_capacity`。
- `NormalizeVolumeDown`：`0.129→0.12`、`0.099→0.09`、`75.0(max=50)→50.0`、`0/负数/NaN→0.0`；`min=0.10` 时 `0.099→0.0`。

> `tickValue` 由经纪商与账户货币决定（USDJPY 的 1 lot tick value 约为 `100000 × 0.001 / USDJPY`，并随汇率变化），上表的 `0.67` 仅为示例假设，代码始终实时读取 `SYMBOL_TRADE_TICK_VALUE`。

日亏损示例（基线 10,000，限制 15%）：权益 9,500 → 回撤 `5.0%` 不阻断；权益 8,500 → 回撤 `15.0%`，`>=` 成立 → 阻断且该次 `justBreached=true`；下一次权益仍 8,500 → `blocked=true`、`justBreached=false`；权益 10,100 → 回撤 `-1.0%` 不阻断。

## 7. 测试建议

1. **MQL5 编译**：在 MetaEditor build 6182/6410 单独编译包含两个 `.mqh` 的最小脚本（`#include "Types.mqh"` + `#include "RiskManager.mqh"` + `#include "DailyLossGuard.mqh"`），确认 0 errors / 0 warnings；再随主 EA 全量编译。
2. **纯逻辑数值对照**：上述 Python 参考脚本已核对本篇示例的数值（0.180/0.360、0.043/0.086、1.73 lots/49.8413 USD、15% 阻断等）。建议在策略测试器/脚本中用断言覆盖：
   - `NormalizeVolumeDown`：低于 min、step 边界、超过 max、非法 symbol、0/负数/NaN。
   - `ComputeStops`：BUY/SELL、ATR/固定点/RR/ATR-TP/固定点 TP、`stopsLevel=0`、SL 与 TP 分别被 `minDist` 拉宽、自定义 `entryPrice>0` 与 `<=0` 回落 tick、非 tick 网格价格的对齐、SL/TP 归零拒绝、未知枚举值拒绝。
   - `ComputeLots`：百分比/固定、`remaining<0` 无限制、`remaining` 小于 min、`remaining` 介于 min 与候选之间、`fixedLots` 超限、保证金需逐 step 降低至满足或低于 min、`OrderCalcMargin` 失败（如无效 symbol）、`slDistance<=0`、`tickSize/tickValue` 无效。
3. **日亏损状态机**：
   - 新账户首次 Update 写入 GV 并设基线=当前权益；同日重启读取旧基线；同日权益跌破阈值仅首次 `justBreached=true`；跨日（`serverTime` 次日）重置基线与 `blocked`。
   - `enabled=false` 或 `limitPercent<=0` 强制不阻断并复位，重新启用后再次 false→true 时 `justBreached=true`。
   - 模拟 GV 写入失败（或清理 GV）时：实例内存基线保持不漂移，并在后续 Update 重试写回；先 EQ 后 DAY 的写入顺序可用断点/日志验证。
   - 多图表同 login：实例 A 初始化基线后，实例 B 同日读取到同一 `BaselineEquity()`；日期跨越时只有一个基线生效。
4. **限制与未验证项**：
   - 未在 MQL5 编译或终端运行验证（无编译器）；`OrderCalcMargin`、`GlobalVariableSet` 返回语义基于 MQL5 标准文档，需编译/运行确认。
   - 固定点/最小距离使用图表级 `_Point`，价格位数用 symbol 的 `SYMBOL_DIGITS`；图表品种与传入 symbol 不一致时 `_Point` 可能与 symbol tick 不匹配（首版单品种图表无此问题）。
   - `OrderCalcMargin` 使用传入 `entryPrice`，实际成交保证金可能因滑点/点差略有差异，属于规格既定算法。
   - `SizingSpec.maxTotalLots` / `maxPositions` 需由调用方转换为 `remainingLotCapacity` 与持仓数检查；未传入正确剩余量时本函数不会另行校验。
   - `CDailyLossGuard` 不负责强平与日志，需主 EA 依据 `justBreached` / `IsBlocked()` 接入。

---

## 8. v1.11 期望值自适应规则与 35% 保证金占用上限

> v1.10 的“无最小样本 + `E≤0` 永久禁止新开仓”会形成吸收态（首笔亏损后永久停止交易），已在本版废弃；以下为当前实现。

### 8.1 输入参数

- `InpUseExpectancySizing`（默认 `true`）：开启期望值自适应与开仓闸门。
- `InpExpectancyMinSamples`（默认 `15`，范围 0–100000）：最小已平仓样本数；`0` 表示无最小样本（仅测试/研究用）。
- `InpExpectancyProbeRiskPct`（默认 `0.10`，范围 `(0,100]`）：满样本且 `E≤0` 时小仓试探的风险百分比。
- `InpMaxMarginUsagePct`（默认 `35.0`，`0` 关闭）：本 EA（本 Magic、全部品种）持仓保证金 + 拟开仓保证金 ≤ 净值 × 该百分比。

### 8.2 规则（`src/ExpectancySizer.mqh`）

- 每个开仓头寸记录 `ticket`、`POSITION_IDENTIFIER` 与开仓时的计划止损风险金额 `riskMoney`（由 `CRiskManager::ComputeLots` 按实际最终手数与价格距离计算）。持仓关闭后 `Sync()` 用 `HistorySelectByPosition(id)` 汇总 `DEAL_PROFIT + DEAL_SWAP + DEAL_COMMISSION + DEAL_FEE` 得净盈亏 `net`，计算 `R = net / riskMoney`。
- `E[R] = sum(R) / count`，统计本 EA 全部已平仓交易，没有滚动窗口；`Sync()` 在开仓前先处理上一笔新闭合交易，使下一笔开仓使用最新的 `E[R]` 与样本数。
- 模式与行为：

| 模式 | 条件 | 新开仓行为 | 百分比风险 | 固定手数风险 |
|---|---|---|---|---|
| `neutral` | `count == 0`（或关闭开关） | 允许 | 基础 1.0 倍 | 正常固定手数 |
| `warming_up` | `0 < count < MinSamples` | 允许 | 基础 1.0 倍（仅积累样本） | 正常固定手数 |
| `scaled` | `count ≥ MinSamples` 且 `E > 0` | 允许 | `InpRiskPercent × E[R]`（上限保护 100%） | 不放大 |
| `probe` | `count ≥ MinSamples` 且 `E ≤ 0`（非有限值除外） | 禁止正常开仓；每品种仅允许 1 笔小仓试探 | `min(InpRiskPercent, InpExpectancyProbeRiskPct)` | 按 `InpExpectancyProbeRiskPct` 的百分比模式计算试探手数 |

- `EntryAllowed()`：未启用、`count <= 0`、或 `count < MinSamples` 返回 true；满样本后返回 true 以进入试算（`E≤0` 时为 probe，`RiskMultiplier()==0`）；只有启用且满样本但 `E` 非有限值等异常才阻断。`RiskMultiplier()`：未启用或未满样本返回 1.0；满样本 `E≤0` 返回 0；`E>0` 返回 `E`。
- 试探仓限制在 `SMC_Trend_EA.mq5::TryEnter` 中执行：`probeMode = InpUseExpectancySizing && g_sizer.IsProbe()`；若本品种自有持仓数 `ownCount >= 1` 则记录 `SKIP ...: probe mode allows one position only` 并返回。试探仓仍是真实持仓，受止损/止盈/反向信号平仓管理，平仓后作为新样本更新 `E[R]`；当 `E` 回到正值时自动切回 `scaled`，样本不断积累，不再存在“永久停止交易”的吸收态。
- 实时模式下 `count/sumR` 写入公共目录 `Common\Files\SMCTrend\expectancy_<login>_<symbol>_<magic>.dat`；策略测试器/优化模式不读不写文件，每次启动从 `count=0` 开始。实时启动时 `AdoptExistingPositions()` 会接管本 EA 已开且带有效止损的持仓（用当前 SL 反推风险金额）；读取状态文件失败则 `OnInit` 失败，避免在未知统计状态下交易。

### 8.3 最小手数保底（`allowMinLotOverRisk`，`src/RiskManager.mqh`）

- 百分比模式按风险预算 `equity × riskPct / 100` 与止损距离计算原始手数，再向手数步长取整。若取整后低于最小手数：未启用保底时返回 `below_min_lot`；`spec.allowMinLotOverRisk=true` 时强制使用最小手数（`candidateSteps = minSteps`），随后仍执行最大持仓数、总手数上限、35% 保证金上限与可用保证金检查，任一不满足即拒单。
- 启用条件：① probe 试探仓（保证小仓试探能落地并积累样本）；② `InpUseExpectancySizing` 开启、已满最小样本且非 probe（即 `scaled` 阶段）的百分比模式。后者修复 v1.11 第一轮回测暴露的新吸收态：`E=+0.036R` 时目标风险 0.018% 低于最小手数所需风险，因 `below_min_lot` 连续拒单 1,128 次，`E` 无法随新样本变化。样本积累期（`warming_up`）不启用保底，仍按基础风险正常取整。
- 保底只影响手数取整下限，不绕过任何风险/持有限制；实际风险金额由最终成交手数重新计算并计入 `riskMoney`，因此 `E>0` 但很小时 `actualRiskPct` 可能高于 `targetRiskPct`（例如目标 0.018%、最小手数实际约 0.094%），日志与报告以实际值为准。

### 8.4 35% 保证金占用上限（`RiskManager.mqh`、`TradeExecutor.mqh`）

- `CTradeExecutor::SumMarginAll(magic, error)` 遍历本 EA 持仓，对每个持仓调用 `OrderCalcMargin(方向, symbol, volume, POSITION_PRICE_CURRENT, margin)` 并汇总；任何一笔价格/保证金无效或调用失败都返回 `-1.0` 并让调用方跳过新开仓（保守处理）。
- `SizingSpec.maxMarginUsagePct` 与 `ownMarginUsed` 传入 `CRiskManager::ComputeLots`。可用上限 `marginAllowance = equity × pct / 100 − ownMarginUsed`；循环中手数候选需同时满足 `margin ≤ freeMargin + 1e-9` 与 `margin ≤ marginAllowance + 1e-9`。若因上限导致连最小手数都无法满足，退化为 `insufficient_margin_cap` 拒绝。
- 约束基于账户**净值**（含浮动盈亏）而非余额；新增持仓后的保证金按经纪商 `OrderCalcMargin` 实时估算，滑点/点差可能造成轻微偏差。

### 8.5 验证与仍存风险

- 规则已在 USDJPY M1、初始 1,000 USD 的 Model 1 回测中成交 1,151 笔（2026.09.01–2026.12.20），模式在 `warming_up/probe/scaled` 间切换 26 次，最终 `n=1151, E=-0.0885R, mode=probe`，证明不再进入吸收态；但期末 899.23 USD（-10.08%）、盈利因子 0.68，整体仍为负期望。
- 回测请求杠杆 1:1000，沙盒报告显示经纪商上限 1:500；35% 保证金上限在该小仓位回测中未成为主要约束，真实 1:1000 原始点差账户仍需用实盘同等条件复核。
- 若用户关闭最小样本（`InpExpectancyMinSamples=0`），会退回 v1.10 吸收态风险；默认 15 及试探机制为本版推荐配置。
