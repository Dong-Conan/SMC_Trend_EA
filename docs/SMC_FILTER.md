# SMC 过滤模块实现说明（`src/SmcFilter.mqh`）

本文记录 EA 原生 SMC 过滤器的实现细节、边界处理和注意事项。算法以 `docs/STRATEGY_SPEC.md` §3.5 为准，接口以 `docs/ARCHITECTURE.md` 为准，配置与状态字段来自 `src/Types.mqh` 的 `SmcConfig` / `SmcState`（本文不修改契约）。

> **定位声明**：本模块是 EA 内部的简化 confluence 过滤（Route A），**不是** TradingView 的 SMC Analytics 指标，也不是其 Pine 代码的移植。两者共享 BOS / CHoCH、Order Block、FVG、premium / discount 等术语，但分形、结构状态机、区域与回踩的定义均由本仓库规格自行约定，阈值和实现细节不同，**结果可能不同**，不能用来互相验证或宣传为同一算法。

## 1. 实现边界

- 头文件保护：`SMCTREND_SMCFILTER_MQH`；只 `#include "Types.mqh"`，不含 `Inputs.mqh`，没有 `input`、全局可变状态、对象读取、文件 I/O、指标句柄、日志/弹窗或外部依赖。
- 纯函数：相同输入必然得到相同输出；不修改 `rates` / `atr`，只写 `state`。内部只有栈上标量和两个按 `n` 分配的局部动态数组。
- K 线约定：`rates` 为**旧→新**排列的已收盘 K 线，`atr` 与 `rates` 等长且同序。模块不调用 `ArraySetAsSeries`，调用方必须保证顺序。
- 无未来函数：判断第 `k` 根 K 线时只使用 `0..k` 的数据；回踩与失效检查通过后缀数组覆盖 `formation+1..n-1`，最终判定只读到 `n-1`。
- 不抛异常：所有失败通过返回值 `false` 和 `state.valid=false` 表达。

## 2. 公共 API 与字段

```mql5
class CSmcFilter
{
public:
   static bool Evaluate(const MqlRates &rates[], const double &atr[], const SmcConfig &cfg, SmcState &state);
};
```

- 返回值：`true` 表示本次评估有效（`state.valid=true`，包括 OFF 模式）；`false` 表示输入/参数/数据不足（`state.valid=false`，所有标志为 false）。
- `SmcConfig`：`mode`、`swingLookback`（主结构分形强度）、`internalLookback`（内部结构分形强度）、`rangeLookback`（溢价/折价区间回看根数）、`zoneLookback`（OB/FVG 候选扫描深度）、`retestBars`（近端回踩窗口根数）、`triggerBars`（内部突破时效）、`displacementAtr`（OB 位移的 ATR 倍数门槛）。
- `SmcState` 输出：`valid`、`bias`（主结构最终偏向 +1/-1/0）、`rangeHigh`、`rangeLow`、`equilibrium`、`discount`、`premium`、`bullZoneRetest`、`bearZoneRetest`、`bullInternalTrigger`、`bearInternalTrigger`、`longAllowed`、`shortAllowed`。

## 3. 参数校验、数据不足与 OFF 语义

### 3.1 OFF 模式

`cfg.mode == SMC_MODE_OFF` 在函数入口**最先**判断：不读取 `rates` / `atr`，不校验其余参数，直接返回 `true`，并令 `state.valid=true`、`longAllowed=true`、`shortAllowed=true`，其余诊断字段置为中性（`bias=0`、区间为 0、各布尔为 false）。理由：SMC 已关闭时，模块不应以外围数据长度/脏数据为由阻断交易；这与主 EA「OFF 不参与决策」的意图一致。

### 3.2 阻断条件（返回 `false`，`state` 全部清零为中性）

| 项目 | 规则 |
|---|---|
| 模式 | 不是 `SMC_MODE_OFF/BASIC/STRICT` 的未知枚举值 |
| 参数 | `swingLookback < 1`、`internalLookback < 1`、`rangeLookback < 1`、`zoneLookback < 0`、`retestBars < 0`、`triggerBars < 0`、`displacementAtr` 非有限或 `< 0` |
| 数组 | `n = ArraySize(rates) < 2`，或 `ArraySize(atr) != n` |
| 结构数据充分性 | `swingLookback > (n-1)/2` 或 `internalLookback > (n-1)/2`（即 `n < 2*strength+1`，整数写法防溢出）。这是确认首个分形所需的最少 K 线数；BASIC 与 STRICT 都要求（两套结构状态机始终都会计算） |
| K 线合法性 | 任一根的 `open/high/low/close` 不是有限数，或 `high < low` |
| 内存 | 后缀数组 `ArrayResize` 失败（实际不会发生，仅作防御） |

> 主 EA 的 `ValidateInputs` 在 SMC 开启时还有更严格的参数下限（见 `SMC_Trend_EA.mq5`）；本模块按上表做模块级防御，不重复主 EA 的 UI 级限制。

### 3.3 窗口参数大于历史长度：截断而不是阻断

规格要求「数据不足时阻断」，但没有把窗口类参数越界列为无效。本实现的处理是**截断到可用历史**，因此不会因 `rangeLookback / zoneLookback / retestBars / triggerBars` 大于 `n` 而越界或额外阻断：

- `rangeLookback > n`：区间窗口截断为全部 `0..n-1` 根。
- `zoneLookback > n`：候选锚点窗口从 0 开始；实际可扫描的锚点数最多 `n-1` 个（见 §4.5）。
- `retestBars > n`：回踩窗口从左边界 `formation+1` 开始，只包含形成日之后的 K 线。
- `triggerBars > n-1`：阈值 `n-1-triggerBars` 为负，任意内部突破都算「近期」。

唯一导致阻断的是 `swingLookback / internalLookback` 的分形确认长度（上表）。这一点在评审时需与「最小数据长度」的整体设计一起确认。

### 3.4 ATR 的局部处理

`atr` 不整列校验。仅当存在 OB 候选（第 `i` 根为反向 K、第 `j=i+1` 根收盘突破）时读取 `atr[j]`：若其非有限或 `<= 0`，**仅跳过该 OB 候选**，不阻断整体评估；FVG 完全不依赖 ATR。原因：主 EA 传入的是 SuperTrend 的内部 ATR，`atr[0..atrPeriod-2]` 天然为 0（预热），这是合法状态；若因此整体阻断，开启 SMC 后历史前段会被误伤。若调用方希望 OB 证据完整，需保证 `n` 足够大（至少覆盖 ATR 预热期）。

## 4. 算法细节（对应 STRATEGY_SPEC §3.5）

### 4.1 分形枢轴（强度 `s`）

对索引 `p`：

- 摆动高点：`high[p] > high[p-s..p-1]`（左侧**严格**大于），且 `high[p] >= high[p+1..p+s]`（右侧**非严格**大于等于，允许等高）。
- 摆动低点：`low[p] < low[p-s..p-1]`（左侧严格小于），且 `low[p] <= low[p+1..p+s]`（右侧非严格小于等于）。
- 确认时机：只有右侧 `s` 根走完后才确认。在第 `k` 根判断时，只有 `p <= k-s` 的枢轴可用；实现中在每一根 `k` 只处理 `p = k-s` 这一个新确认的枢轴（从 `k=2s` 开始循环，`p` 从 `s` 递增到 `n-1-s`）。
- 左侧严格、右侧非严格意味着「右侧等高平台」允许前者成立，而左侧等高会使两者都不成立；比较为 `double` 直接比较，无容差。

### 4.2 结构状态机（主结构 `swingLookback`，内部结构 `internalLookback`）

两套结构用同一函数独立计算，只有强度不同。状态：`bias`（初始 0）、`lastDir`、`lastIndex`（初始 -1）、当前未失效的活跃高点 `activeHigh`、活跃低点 `activeLow`（各带 `has` 标志）。

按时间顺序对 `k = 2s .. n-1`：

1. **先纳入确认的枢轴** `p = k-s`：若是摆动高点，`activeHigh = high[p]`；若是摆动低点，`activeLow = low[p]`。新确认的枢轴会**替换**同侧尚未被突破的旧活跃位（无论更高还是更低）。
2. 取 `c = close[k]`：
   - 若存在活跃高点且 `c > activeHigh`：**向上突破**，`bias=+1`、`lastDir=+1`、`lastIndex=k`，并使该高点失效（`hasHigh=false`）。
   - 若存在活跃低点且 `c < activeLow`：**向下突破**，`bias=-1`、`lastDir=-1`、`lastIndex=k`，并使该低点失效。
3. 收盘价**等于**活跃位不构成突破（严格 `>` / `<`）。

说明：

- **BOS / CHoCH 命名不存储**，只保留方向与偏向：与突破前 `bias` 同向的突破在语义上是 BOS（趋势延续），反向突破是 CHoCH（结构反转）；初始 `bias=0` 的第一次突破两者都不是，只是建立初始偏向。
- 最终输出的 `state.bias` 是**主结构**的偏向；内部结构偏向不直接输出，只用于内部触发。
- 有效期：未失效的活跃位一直保留到被收盘突破，或被同侧新的确认枢轴替换。
- 边界情形：若某根 K 线同时满足 `close > activeHigh` 和 `close < activeLow`（仅当活跃高点低于活跃低点时可能出现，例如刚确认一个更低的高点而旧的低点仍未被突破），实现**先判多、后判空**，空头突破后写，因此最终 `bias/lastDir/lastIndex` 取空头，两侧活跃位都失效。该情形在正常趋势数据中罕见，但结果确定。

### 4.3 内部结构触发（`internalLookback`、`triggerBars`）

- `threshold = (n-1) - triggerBars`。
- `bullInternalTrigger = (internalLastDir == +1 且 internalLastIndex >= 0 且 internalLastIndex >= threshold)`；空头对称。
- 等价含义：内部结构最后一次突破发生在最近的 `triggerBars + 1` 根 K 线内（含最后一根；`triggerBars=0` 表示只有最后一根突破才算）。时效在**最终** `n-1` 处判断，输出只反映最新状态，不含历史逐根触发序列。
- 内部突破方向即内部偏向（`lastDir == bias`）；与主结构偏向是否一致由最终允许条件（`bias==±1`）约束，而不是在触发里提前过滤。

### 4.4 滚动溢价 / 折价

- 区间起点 `rangeStart = max(0, n - rangeLookback)`；在 `[rangeStart, n-1]` 取 `rangeHigh = max(high)`、`rangeLow = min(low)`。
- `equilibrium = rangeHigh*0.5 + rangeLow*0.5`（与 `(high+low)/2` 等价，写法避免先加溢出）。
- `discount = close[n-1] < equilibrium`；`premium = close[n-1] > equilibrium`；恰好等于时两者都为 false。
- 注意：区间取的是滚动窗口的最高/最低价中点，不是收盘价中位数，也不是斐波那契比例。

### 4.5 订单块 OB（受 `zoneLookback`、`displacementAtr` 约束）

- 候选锚点 `i` 从 `max(0, n-1-zoneLookback)` 到 `n-2`，形成根 `j = i+1`（`formation`）。`zoneLookback` 即候选锚点数：`0` 不扫描任何锚点；`1` 只扫描 `i=n-2`；`>n-1` 时截断为从 0 开始。
- **看涨 OB**：第 `i` 根为阴线（`close[i] < open[i]`），第 `j` 根收盘向上突破 `close[j] > high[i]`；位移 `close[j] - low[i] >= displacementAtr * atr[j]`；区域为 `[low[i], high[i]]`（第 `i` 根整根范围）。
- **看跌 OB**：第 `i` 根为阳线（`close[i] > open[i]`），第 `j` 根收盘向下跌破 `close[j] < low[i]`；位移 `high[i] - close[j] >= displacementAtr * atr[j]`；区域为 `[low[i], high[i]]`。
- 位移从锚点的**远侧影线**量起（看涨用 `low[i]`，看跌用 `high[i]`），而不是从开盘价或收盘价量起；`atr[j]` 为形成根（突破根）的 ATR。`displacementAtr=0` 时门槛为 0，只要突破即成立。
- 十字星（`close == open`）不作 OB 锚点。

### 4.6 公允价值缺口 FVG

三根 K 线 `(j-2, j-1, j)`，其中 `j = i+1`、`j-2 = i-1`，因此 FVG 至少需要 `i >= 1`（`j >= 2`）：

- **看涨 FVG**：`low[j] > high[j-2]`，区域 `[high[j-2], low[j]]`（第一根的高点与第三根的低点之间的缺口）。
- **看跌 FVG**：`high[j] < low[j-2]`，区域 `[high[j], low[j-2]]`。
- 严格不等式：两侧相等不算缺口。FVG 不检查实体颜色、位移或 ATR（`displacementAtr` 只作用于 OB）。

### 4.7 失效与回踩（OB / FVG 共用）

对形成根为 `formation`、区域 `[zoneBottom, zoneTop]` 的候选：

1. **失效**：在 `formation+1 .. n-1` 中，任一收盘价越过**远侧边缘**即失效——看涨为 `close < zoneBottom`，看跌为 `close > zoneTop`；恰好等于不失效。实现用收盘价的后缀最小值/最大值数组做 O(1) 判断。
2. **回踩窗口**：只取最近 `retestBars` 根，且必须晚于形成根：`first = max(n - retestBars, formation + 1)`；若 `retestBars <= 0` 或 `first > n-1` 则为无回踩。因此刚形成的区域可用回踩根数可能少于 `retestBars`；形成在最后一根（`formation=n-1`）没有后续 K 线，不可能满足回踩。
3. **相交**：回踩根 `t` 满足 `low[t] <= zoneTop && high[t] >= zoneBottom`（含边界，影线触及也算）。
4. **近端守住**：看涨要求回踩根 `close[t] >= zoneBottom` 且最后一根收盘 `close[n-1] >= zoneBottom`；看跌要求 `close[t] <= zoneTop` 且 `close[n-1] <= zoneTop`。最后一根的条件与「失效」检查实际上是同一约束（若最后一根越过远侧边缘已先失效），这里保留为显式防御。
5. 只要存在**至少一个**同时通过位移（OB）与失效/回踩检查的看涨 OB 或看涨 FVG，`bullZoneRetest=true`；看跌对称。状态位不区分是 OB 还是 FVG。

### 4.8 最终决策

`state` 的偏向、区间、区域标志、内部触发在 `BASIC` 与 `STRICT` 下都会填写（`BASIC` 也会计算区域与内部触发，仅作诊断，不参与放行）。`longAllowed / shortAllowed` 按模式：

| 模式 | `valid` | `longAllowed` | `shortAllowed` |
|---|---|---|---|
| `SMC_MODE_OFF` | `true` | `true` | `true` |
| `SMC_MODE_BASIC` | `true`（数据充分时） | `bias==+1 && discount` | `bias==-1 && premium` |
| `SMC_MODE_STRICT` | `true`（数据充分时） | `bias==+1 && discount && bullZoneRetest && bullInternalTrigger` | `bias==-1 && premium && bearZoneRetest && bearInternalTrigger` |

由于 `bias` 互斥，`longAllowed` 与 `shortAllowed` 不可能同时为 true；两者可以同时为 false。

### 4.9 复杂度

- 两套结构：`O(n * (swingLookback + internalLookback))` 次比较（每个新确认枢轴检查左右各 `s` 根）。
- 区间：`O(min(rangeLookback, n))`；后缀收盘价：`O(n)`。
- 区域：`O(zoneLookback * retestBars)` 次常数比较，每个候选最多检查回踩窗口内每根一次；一旦某侧已确认即跳过该侧后续候选。
- 内存：`O(n)`（两个后缀数组）。`n≈1000、zoneLookback≈100、retestBars≈5` 时计算量可忽略，不存在 `O(n^3)`。

## 5. Python 参考实现与测试

- 文件：`tests/test_smc_reference.py`（仅标准库）。`SmcConfig` / `SmcState` / `Bar` 数据类、`evaluate(rates, atr, cfg, state=None)` 以及逐行镜像 MQL5 的 `_compute_structure`、`_zone_retest_valid`、`_is_swing_high`、`_is_swing_low` 等函数；逻辑（含校验顺序与边界写法）与 `src/SmcFilter.mqh` 一一对应。
- 测试使用确定性合成 K 线，覆盖：分形确认时机与强度、主/内部结构独立、BOS→CHoCH→BOS、收盘等于位不突破、内部触发时效边界（含最后一根突破与 `triggerBars` 很大）、溢价/折价/均衡相等、滚动区间截断、OB 正/反例（位移门槛、ATR 形成根、相反颜色、回踩窗口仅最近 N 根、无效 ATR 仅跳过候选）、FVG 正/反例、失效边界（`<` vs `==`）、区域形成在最后一根、BASIC vs STRICT 的逐项差异、OFF 对空数组/短数组仍放行、未知模式阻断、`n` 过小、数组长度不一致、非法 OHLC、参数非法、窗口参数大于 `n` 的截断、镜像对称性（400 组随机确定性数据）与历史不足阻断（150 组）。
- 运行：`python tests/test_smc_reference.py`（本机 Python 3.9.7）。结果：**54 个测试全部通过（Ran 54 tests, OK）**。
- 参考测试验证的是**算法逻辑与边界约定**，不能替代 MQL5 编译或运行时验证。

### 5.1 编译探针（补充证据）

在仓库外临时目录 `D:\DeepSeek_works\tmp\smc-build\probe\` 用 `Types.mqh` + `SmcFilter.mqh` 构建了 `check_smc.mq5` 探针（在 `OnStart` 中以动态 `MqlRates` / `double` 数组分别调用 `STRICT` 与 `OFF` 的 `CSmcFilter::Evaluate`），通过 `tools\compile.ps1` 由 MetaEditor 5.0.0.6410 编译：**0 errors, 0 warnings**（日志 `D:\DeepSeek_works\tmp\smc-build\out\compile.log`）。该探针是临时验证物，不属于交付文件；它只证明本模块独立编译通过，**整 EA 联合编译、MT5 策略测试器运行以及与 Python 参考实现的逐根运行对比尚未执行**。

## 6. 风险与注意事项

1. **不是 SMC Analytics**：本实现不含指标里的对象绘制、多周期、流动性/扫损、Equal Highs/Lows、Inducement、成交量或日线偏向等概念；OB/FVG/结构均为本规格的简化规则，与第三方指标或不同交易者的 SMC 定义可能存在系统性差异。
2. **默认关闭**：主 EA 中 `InpSmcMode` 默认 `SMC_MODE_OFF`；开启 `BASIC` / `STRICT` 会改变入场数量与时机，必须重新回测和前测。
3. **数据不足即拒绝**：SMC 开启且 `n < 2*max(swingLookback, internalLookback)+1` 时返回无效/两侧禁止，会阻止新入场；请确保主 EA 传入的历史长度大于该下限（并足够覆盖 ATR 预热，以便 OB 可被识别）。
4. **窗口语义**：`rangeLookback / zoneLookback / retestBars / triggerBars` 超过历史时按 §3.3 截断而非阻断；若产品上希望「窗口大于历史即视为数据不足」，需要修改模块与测试，并同步规格。
5. **ATR 局部跳过**：ATR 预热区（0 或非正）上的 OB 候选会被忽略；如果一段行情中只有预热期的 OB 候选而 FVG 也不满足，`*ZoneRetest` 可能为 false，这是设计取舍的结果。
6. **严格收盘与容差**：所有突破、缺口、回踩相交均为精确 `double` 比较，没有点差/容差参数；不同品种精度或经纪商报价差异可能改变边界结果。
7. **典型失效场景**：`strict` 同时依赖主结构偏向、折价/溢价、同向区域回踩与同向内部突破，条件较严格，可能长时间两侧都不放行；这属于策略设计，不是 bug。
8. **验证局限**：尚未在 MT5 运行时与 Python 参考实现做逐根对拍，也未验证真实行情下的信号质量；不能把本文档或参考测试当作真实市场有效性的证明。
