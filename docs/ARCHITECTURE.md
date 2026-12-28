# SMC Trend EA — 模块接口与分工（实现契约）

所有源码位于 `src/` 同一目录，主 EA 用 `#include "Types.mqh"` 等相对包含。不得引入 MQL5 标准库以外的第三方代码；只使用 MT5 内置 `<Trade\Trade.mqh>`。

## 文件所有权

| 文件 | 负责人 | 说明 |
|---|---|---|
| `src/Types.mqh`, `src/Inputs.mqh`, `src/SMC_Trend_EA.mq5`, `src/SignalEngine.mqh` | lead | 枚举结构、输入、主流程、纯信号判定 |
| `src/SuperTrend.mqh`, `src/EmaTrend.mqh` | signal-dev | 纯计算 + iMA 读取 |
| `src/SmcFilter.mqh`, `docs/SMC_FILTER.md`, `tests/test_smc_reference.py` | smc-dev | 原生 SMC 过滤 |
| `src/RiskManager.mqh`, `src/DailyLossGuard.mqh` | risk-dev | 止损止盈/手数/日亏损 |
| `src/TradeExecutor.mqh`, `src/InstanceLock.mqh`, `src/Journal.mqh` | exec-dev | 交易执行、锁、日志 |
| `tools/*`, `tests/*`(除 test_smc_reference.py)、compile/backtest 报告 | build-dev | 安全构建与测试工具 |
| `README.md`, `docs/RESEARCH_NOTES.md`, `docs/INSTALL.md`, `docs/PARAMETERS.md`, `docs/RISK_NOTES.md` | docs-dev | 用户文档 |
| `presets/*.set`, 集成审查 | lead | 预设与最终验收 |
| 独立审查报告 `docs/REVIEW.md` | qa-reviewer | 编译/逻辑/安全审查 |

## 头文件保护

每个 `.mqh` 使用 `#ifndef SMCTREND_<NAME>_MQH / #define ... / #endif`。包含顺序：主 EA 先 `Types.mqh`，再模块。模块只包含自身需要的头文件（`Types.mqh` 必须有保护，可重复包含）。

## 模块 API（签名必须与实现一致）

### `SuperTrend.mqh`
```mql5
class CSuperTrend
  {
public:
   // rates: oldest -> newest (non-series), size n. Outputs resized to n (non-series).
   static bool Calculate(const MqlRates &rates[], int atrPeriod, double multiplier, ENUM_ST_SOURCE source,
                         double &atrOut[], double &lineOut[], int &dirOut[]);
   // Convenience: latest bar result.
   static bool GetLatest(const MqlRates &rates[], int atrPeriod, double multiplier, ENUM_ST_SOURCE source,
                         STResult &res);
  };
```
返回 false 当参数无效/长度不足（至少 `atrPeriod+2`）；数组必须 `ArrayResize` 到 n 并全部赋值（预热阶段 atr=0, line=0, dir=0）。

### `EmaTrend.mqh`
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
`Init` 创建 `iMA(symbol, tf, period, 0, MODE_EMA, PRICE_CLOSE)` 两个句柄，失败返回 false；`Read` 取 shift 1、2 共 2 个值，数据不足/空值/非法返回 false 且 `state.valid=false`；否则按规格填充。`Deinit` 释放句柄（可重复调用）。不允许在 `Read` 中 `Sleep` 或阻塞等待历史。

### `SmcFilter.mqh`
```mql5
class CSmcFilter
  {
public:
   // rates oldest->newest closed bars; atr same size as rates.
   static bool Evaluate(const MqlRates &rates[], const double &atr[], const SmcConfig &cfg, SmcState &state);
  };
```
严格遵守 `STRATEGY_SPEC.md §3.5`；`mode=OFF` 返回有效且均允许；长度不足或无效输入返回 false 并把 `longAllowed/shortAllowed=false`、`valid=false`。只有 0/1 层循环，不得过度 O(n^3)（建议区域扫描 O(zoneLookback*retestBars) 或 O(n)）。

### `RiskManager.mqh`
```mql5
class CRiskManager
  {
public:
   static double NormalizeVolumeDown(const string symbol, double lots);
   static bool ComputeStops(const string symbol, int direction, double entryPrice, double atr,
                            const ProtectionSpec &spec, double &sl, double &tp,
                            double &slDistance, double &tpDistance, string &reason);
   static bool ComputeLots(const string symbol, int direction, double entryPrice, double slDistance,
                           double equity, double freeMargin, double remainingLotCapacity,
                           const SizingSpec &spec, double &lots, double &riskMoney, string &reason);
  };
```
- `ComputeStops`：按规格 §6.2；内部用 `SymbolInfoTick` 最新 tick 计算 spread 和入场参考；`entryPrice` 若 >0 用调用方传入参考价，否则取 tick 相应侧；返回最终价和对齐后的实际距离。无效参数/结果返回 false + reason。
- `ComputeLots`：按规格 §6.1；`remainingLotCapacity < 0` 表示无总手数上限；调用 `OrderCalcMargin`；`remainingLotCapacity` 按 lot step 向下对齐后限制手数。返回实际风险金额（按 lossPerLot*lots，可能小于预算）。

### `DailyLossGuard.mqh`
```mql5
class CDailyLossGuard
  {
public:
   CDailyLossGuard();
   bool Init(long accountLogin);
   // Call every tick. equity=AccountInfoDouble(ACCOUNT_EQUITY), serverTime=TimeCurrent().
   // Returns current blocked state; justBreached=true only on transition false->true.
   bool Update(double equity, datetime serverTime, double limitPercent, bool enabled, bool &justBreached);
   bool IsBlocked() const;
   double BaselineEquity() const;
   double CurrentDrawdownPct(double equity) const;
  };
```
规格 §6.4；GV 名称固定；`limitPercent<=0` 或 `!enabled` 时视为不阻断（但仍可更新基线）。`serverTime` 若不是经纪商时间由主 EA 传 `TimeCurrent()`。

### `TradeExecutor.mqh`
```mql5
class CTradeExecutor
  {
public:
   CTradeExecutor();
   bool Init(const string symbol, long magic, int slippagePoints, int maxRetries);
   int CountPositions(const string symbol, long magic, int typeFilter) const; // typeFilter: -1 any, POSITION_TYPE_BUY/SELL
   bool HasPosition(const string symbol, long magic, int typeFilter) const;
   double SumVolumeAll(long magic, int typeFilter) const; // all symbols
   int ClosePositions(const string symbol, long magic, int typeFilter, string &error);
   bool OpenMarket(const string symbol, int direction, double lots, double slDistance, double tpDistance,
                   string &error, ulong &ticket);
  };
```
- `ClosePositions`：收集该 symbol+magic(+typeFilter) 的所有 ticket 后逐个 `PositionClose`，对可重试错误重试；返回成功平掉的个数；仍残留的持仓数写入 `error`（同时返回 error 文本）；不抛异常。`error` 置空表示全部成功。
- `OpenMarket`：每次尝试刷新 tick，按 `ASK/BID ± distance` 重算 SL/TP 并按 tick size/digits 归一化，使用 `CTrade` 发送；成功 ticket=成交单号（`ResultOrder()` 或 deal），失败 error 含 retcode/comment。方向使用 `SMCTREND_DIR_BUY/SELL`。
- 只平 `magic == InpMagicNumber` 的持仓。

### `InstanceLock.mqh`
```mql5
class CInstanceLock
  {
public:
   CInstanceLock();
   bool Init(const string symbol, long accountLogin, int timeoutSeconds, bool enabled);
   bool IsOwner();
   void Heartbeat();
   void Release();
   string Name() const;
  };
```
规格 §6.5。Strategy Tester/optimizer 自动 `enabled=false` 且 `IsOwner()==true`。`Init` 时 `INIT` 校验 timeout≥3；任何 GlobalVariable 异常不得导致崩溃。`IsOwner` 在非 tester 下每次调用先尝试续期（若仍是锁主）或抢占过期锁，并返回当前是否锁主。

### `Journal.mqh`
```mql5
class CJournal
  {
public:
   CJournal();
  ~CJournal();
   bool Init(long accountLogin, const string symbol, ENUM_TIMEFRAMES tf, bool enabled);
   void Deinit();
   void Info(const string module, const string message);
   void Warn(const string module, const string message);
   void Error(const string module, const string message);
   void Trade(const string action, const string details);
  };
```
所有级别都 `PrintFormat` 到 Experts 日志；启用文件时追加写 Common\Files\SMCTrend 下 CSV（UTF-8/ANSI 均可），每行 `server_time;level;module;message`，消息内分号/换行替换为空格；文件不可写时只打印一次警告并继续。析构/Deinit 关闭句柄。

### `SignalEngine.mqh`（lead）
纯函数结构，不依赖句柄；主 EA 调用。

## 集成约定

- 主 EA 只使用上述 API；若实现需要调整签名，必须第一时间通知 lead，不得静默改调用约定。
- 所有模块不得自行下单（仅 `TradeExecutor` 封装 `CTrade`），不得声明 `input` 变量（仅 `Inputs.mqh`）。
- 子代理不得修改他人拥有的文件。可以新增自己名下文件与测试；`docs/` 中自己的文档可写。
- 交付时报告：变更文件、关键算法要点、未决风险/测试建议。

## 编译与测试环境约束

- **严禁**替换/修改 `E:\ICMarkets MT5` 安装目录下的可执行文件或用户配置。用户已拒绝先前的二进制替换尝试。
- 复制源码到 `E:\ICMarkets MT5\MQL5\Experts\SMC_Trend_EA\` 供终端加载是允许的；但运行中的终端加载的 .ex5 可能被占用，编译输出优先放仓库 `dist/`。
- MetaEditor 当前启动崩溃（0x80000004），build-dev 可以研究安全可行的编译方式（例如修复只读日志/临时目录问题、在 workspace 内做独立便携副本、检查策略测试器命令），但**不得**修改安装目录二进制、不得关闭用户 MT5、不得绕过权限提示；若无法解决，如实报告。

