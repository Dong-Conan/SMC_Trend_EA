# 信号模块实现说明（SuperTrend / EmaTrend）

本文记录 `src/SuperTrend.mqh`、`src/EmaTrend.mqh` 的实现细节，与 `docs/STRATEGY_SPEC.md` §3.1/§3.2 及 `docs/ARCHITECTURE.md` 的接口契约一一对应。两个头文件都只 `#include "Types.mqh"`，不包含 `Inputs.mqh`，没有 `input` 变量，没有 `Sleep`、弹窗或日志输出。

## 1. CSuperTrend（`src/SuperTrend.mqh`）

头文件保护：`SMCTREND_SUPERTREND_MQH`。

### 1.1 公共 API（已按 ARCHITECTURE.md 实现，未改动契约）

```mql5
class CSuperTrend
{
public:
   static bool Calculate(const MqlRates &rates[], int atrPeriod, double multiplier,
                         ENUM_ST_SOURCE source, double &atrOut[], double &lineOut[], int &dirOut[]);
   static bool GetLatest(const MqlRates &rates[], int atrPeriod, double multiplier,
                         ENUM_ST_SOURCE source, STResult &res);
};
```

- `rates` 为**旧→新**排列的非序列数组（`ArraySetAsSeries` 不会被调用；调用方传入前需保证顺序，`Calculate` 内部按 `[0] = 最旧` 读取）。
- 输出数组按 `n = ArraySize(rates)` 调整长度并**每个元素都赋值**：预热期 `atrOut=0.0`、`lineOut=0.0`、`dirOut=0`；有效期写入 ATR、ST 线和方向（+1 多 / -1 空，与 `SMCTREND_DIR_BUY/SELL` 一致）。
- 参数/数据无效或 K 线不足时**不抛错**：`atrOut/lineOut/dirOut` 被 `ArrayResize(..., 0)` 清空并返回 `false`；`GetLatest` 把 `res` 重置为中性（`valid=false, dir=0, prevDir=0, line=0, atr=0, flipUp=false, flipDown=false`）。

### 1.2 校验规则（返回 `false` 的情形）

| 项目 | 规则 |
|---|---|
| `atrPeriod` | `< 1` 或过大（`(long)atrPeriod + 2 > n`，防整数溢出） |
| `multiplier` | 非有限（NaN/Inf）或 `<= 0` |
| `source` | 不是 `ST_SOURCE_HL2(0)` / `ST_SOURCE_CLOSE(1)` |
| 长度 | `n < atrPeriod + 2`（至少要有最后一个已确认的翻转判断：`i0 = atrPeriod-1` 再加上 `i0+1`） |
| 每根 K 线 | `high/low/close` 均为有限正数、不是 `EMPTY_VALUE`（`DBL_MAX`）、`< 1e300`，且 `high >= low` |
| 中间结果 | `src`、`basicUpper/basicLower` 非有限时返回 `false`（极端乘数溢出保护）；最终 ATR/band/line 非有限同样返回 `false` |

> 说明：`MathIsValidNumber()` 会把 `EMPTY_VALUE == DBL_MAX` 判为“有限”，因此额外做了 `v == EMPTY_VALUE` 与 `< 1e300` 检查，避免未初始化数据被当成价格。

### 1.3 算法（严格对应 STRATEGY_SPEC §3.1，全部 `double` 运算，无 look-ahead）

设 `i0 = atrPeriod - 1`，TR/ATR 数组下标从 `0` 开始：

1. **TR**：`TR[0] = high[0] - low[0]`；`TR[i] = MathMax(high[i]-low[i], MathMax(|high[i]-close[i-1]|, |low[i]-close[i-1]|))`。
2. **ATR（Wilder RMA）**：`ATR[i0] = 前 atrPeriod 个 TR 的算术平均`；`ATR[i] = (ATR[i-1]*(atrPeriod-1) + TR[i]) / atrPeriod`（等价于 `prev + (TR - prev)/period`，这里用乘加形式减少舍入路径）。`i < i0` 的 `atrOut=0`。
3. **Source**：`HL2 = (high+low)/2` 或 `close`。
4. **名义带**：`basicUpper = src + multiplier*ATR`，`basicLower = src - multiplier*ATR`。
5. **最终带棘轮（final band ratchet）**：
   - `i == i0`：`finalUpper = basicUpper`、`finalLower = basicLower`、`dir = -1`（`SMCTREND_DIR_SELL`）、`line = finalUpper`。
   - `i > i0`：
     - `finalUpper = basicUpper`；若 `!(basicUpper < finalUpperPrev || close[i-1] > finalUpperPrev)` 则 `finalUpper = finalUpperPrev`；
     - `finalLower = basicLower`；若 `!(basicLower > finalLowerPrev || close[i-1] < finalLowerPrev)` 则 `finalLower = finalLowerPrev`；
   - 即名义上轨只能下移（或前收突破上轨时重置），名义下轨只能上移（或前收跌破下轨时重置）。
6. **收盘确认翻转**（严格不等号）：
   - `dir = dirPrev`，`flipUp = flipDown = false`；
   - 若 `dirPrev == -1 && close[i] > finalUpper`：`dir = +1`、`flipUp = true`；
   - 否则若 `dirPrev == +1 && close[i] < finalLower`：`dir = -1`、`flipDown = true`；
   - `close[i] == finalUpper/finalLower` **不翻转**。
7. **ST 线**：`dir == +1 → line = finalLower`；`dir == -1 → line = finalUpper`。`i < i0` 的 `line=0`、`dir=0`。
8. **GetLatest**：内部对 `rates[:]` 调用 `Calculate`，输出 `STResult`：`valid = (ok && i0 >= 1)`（最后两根都处于有效期，即至少 `atrPeriod+2` 根）；`dir = dirOut[n-1]`、`prevDir = dirOut[n-2]`、`line = lineOut[n-1]`、`atr = atrOut[n-1]`（最后一根已收盘 K 线的状态/线/ATR）；`flipUp = (dir==+1 && prevDir==-1)`、`flipDown = (dir==-1 && prevDir==+1)`（两者互斥）。

边界补充：
- `atrPeriod == 1` 时 `i0 == 0`，第 0 根即有效（`ATR[0]=TR[0]`，方向按规范种子为 `-1`、`line=finalUpper`）；`n >= 3` 才有 `valid=true` 的 `GetLatest`。
- 返回 `true` 时 `i0 >= 0`，输出数组至少包含预热段与一个有效 bar。

## 2. CEmaTrend（`src/EmaTrend.mqh`）

头文件保护：`SMCTREND_EMATREND_MQH`。

### 2.1 公共 API

```mql5
class CEmaTrend
{
public:
   CEmaTrend();
   ~CEmaTrend();
   bool Init(const string symbol, ENUM_TIMEFRAMES tf, int fastPeriod, int slowPeriod);
   void Deinit();
   bool Read(EmaTrendState &state, bool requireBothSlopes) const;
};
```

### 2.2 实现要点

- **句柄**：`Init` 校验 `StringLen(symbol) > 0` 且两个周期 `>= 1`（不要求 fast < slow，翻转/交叉判断对任意周期都成立），分别用 `iMA(symbol, tf, fastPeriod, 0, MODE_EMA, PRICE_CLOSE)`、`iMA(symbol, tf, slowPeriod, 0, MODE_EMA, PRICE_CLOSE)` 创建句柄；任一失败返回 `false` 释放已建句柄并 `Deinit`。重复 `Init` 先 `Deinit` 旧句柄。`Init` 不等待历史数据（无 `Sleep` 循环）。
- **`Deinit` / 析构**：只对 `!= INVALID_HANDLE` 的句柄调用 `IndicatorRelease` 并立刻置回 `INVALID_HANDLE`，可重复调用；析构函数调用 `Deinit()`。
- **数据读取（仅已收盘 K 线，shift 1 与 shift 2）**：
  ```mql5
  double fastBuf[]; double slowBuf[];
  ArraySetAsSeries(fastBuf, true); ArraySetAsSeries(slowBuf, true);   // 必须为动态数组
  if(CopyBuffer(h, 0, 1, 2, buf) != 2) ...                            // 失败返回 false
  ```
  `ArraySetAsSeries(dynamic[], true)` 使逻辑下标 `[0]` 对应刚复制区间的最右端，即 **`[0] = 最近已收盘 bar（shift 1）`，`[1] = 倒数第二根已收盘 bar（shift 2）`**。注意：`CopyBuffer` 物理内存始终是旧→新，与 `as_series` 标志无关；因此绝不能把静态数组 `double buf[2]` 传给 `ArraySetAsSeries`（会失败并导致 `[0]/[1]` 反转）。
- **`Read` 逻辑**：
  1. 先重置 `state` 为全零 + `valid=false`（`fastNow/fastPrev/slowNow/slowPrev=0, bullish=false, bearish=false`）。
  2. 未 `Init`/句柄无效/`CopyBuffer != 2`/数组长度 `< 2` → 返回 `false`，`state.valid=false`（绝不把 0 当价格）。
  3. 校验四个值：`> 0`、非 `EMPTY_VALUE`、`MathIsValidNumber`、`< 1e300`；不通过 → `false`。
  4. 赋值 `fastNow=buf[0](shift1)`、`fastPrev=buf[1](shift2)`、`slowNow/slowPrev` 同理。
  5. `bullish = (fastNow > slowNow) && (!requireBothSlopes || (fastNow > fastPrev && slowNow > slowPrev))`；`bearish = (fastNow < slowNow) && (!requireBothSlopes || (fastNow < fastPrev && slowNow < slowPrev))`；均为严格不等号，相等/走平 → 两者 `false`；`valid=true`，返回 `true`。
- `Read` 为 `const`，不修改句柄；`Init/Deinit` 非线程安全，按 EA 单线程调用约定使用。

## 3. 测试（`tests/test_signal_reference.py`）

纯标准库 Python 参考实现（镜像上述两个类的逻辑与校验），运行：

```bash
cd D:\DeepSeek_works\SMC_Trend_EA
python tests/test_signal_reference.py
```

当前结果：**13 passed, 0 failed, 13 total**。覆盖：

- SuperTrend 手算 8 根 K 线（period=3, mult=2.0, HL2）：逐根精确验证 TR/ATR（分数形式）、棘轮、翻转、`line`、`dir`；
- `ST_SOURCE_CLOSE` 与 `ST_SOURCE_HL2` 结果差异；棘轮“上轨只降/下轨只升/前收突破重置”规则；
- 最小长度边界 `period+2`（`period+1` 拒绝并清空输出）；`period=1` 边界（种子 bar、收盘等于上轨不翻转、严格突破才翻转）；
- 无效输入（period<=0、乘数 NaN/Inf/<=0、未知 source、空数组、NaN/Inf/EMPTY_VALUE/0/负价格、high<low、乘数溢出）返回 `false`、输出清空、`GetLatest` 中性；
- 200 根确定性合成数据、5 组参数下的**前缀一致性**（每个前缀重算结果与全量一致）与 `GetLatest` 的 `dir/prevDir/line/atr/flipUp/flipDown` 标志、多空翻转均出现；
- EMA 多空/斜率要求/过渡/走平/相等/非法值（0、负、NaN、Inf、EMPTY_VALUE）与 `valid` 标志；
- 头文件静态契约检查：类/方法签名、`ArrayInitialize` 输出清零、`ArraySetAsSeries` 动态数组用法、`CopyBuffer(..., 0, 1, 2, ...)`、无 `input`、无 `Sleep/Alert/MessageBox`、只包含 `Types.mqh`。

## 4. 风险与假设

1. **编译状态**：已用 build-dev 的 `tools/compile.ps1` 对两个头文件做独立探针编译（`D:\DeepSeek_works\tmp\signal-build\probe\check_signal.mq5`，包含 `Types.mqh/SuperTrend.mqh/EmaTrend.mqh` 并实例化 `CSuperTrend::GetLatest`、`CSuperTrend::Calculate`、`CEmaTrend::Init/Read/Deinit` 及析构），MetaEditor 5.0.0.6410 结果 **0 errors, 0 warnings**（日志 `D:\DeepSeek_works\tmp\signal-build\probe-out\compile.log`）。整 EA 联合编译由 build-dev/lead 负责；本次尝试 `tools/compile.ps1` 时主文件在包含 `SmcFilter.mqh` 处停止（该文件属其他模块，尚未就绪），尚未到达其余模块的语义检查。
2. **K 线数组按约定为旧→新非序列数组**；若调用方传入 `ArraySetAsSeries(rates, true)` 的序列数组，本实现不会自动纠正（MQL5 的 `MqlRates` 数组无法可靠探测序列标志），结果会错位。`SignalEngine` 已使用非序列方式读取，需在接入时保持。
3. **浮点严格比较**：棘轮与翻转判断按规范的严格 `<`/`>` 语义，没有引入 epsilon；参考测试用精确分数/浮点相等验证。
4. **`STResult.atr/line` 为最后一根已收盘 K 线的值**（`rates[n-1]`），`prevDir` 为 `rates[n-2]` 的方向；若 UI 需要翻转发生 bar 的 ATR 或 line，需另行约定字段。
5. **EMA 句柄按文档约定只读取已收盘 bar**：测试环境在开盘瞬间 freshly-formed bar 尚在形成中时，shift 1 已是上一根完整收盘 bar；若券商历史同步延迟，`CopyBuffer` 返回 `< 2` 时 `Read` 会持续返回 `false`，由上层决定是否阻塞或降级。
6. **`MathIsValidNumber` 对 `EMPTY_VALUE` 不敏感**（`DBL_MAX` 是有限数），代码已显式排除 `EMPTY_VALUE` 与 `>= 1e300` 的极端值；`MqlRates.tick_volume` 等未使用字段不参与校验。
7. **`GetLatest` 每次重算整段**（O(n)），`SignalEngine` 每根新 bar 调用一次，1000 根规模开销可忽略；若后续需要增量计算可再优化，但接口不变。
