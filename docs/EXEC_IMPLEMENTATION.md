# 执行层实现说明（TradeExecutor / InstanceLock / Journal）

适用版本：`src/TradeExecutor.mqh`、`src/InstanceLock.mqh`、`src/Journal.mqh`（MQL5 / MetaTrader 5）。
三个头文件均不声明任何 `input`，参数全部来自主 EA 的输入或内置函数；常量与枚举取自 `src/Types.mqh`。

---

## 1. `CTradeExecutor`（`src/TradeExecutor.mqh`）

依赖：`Types.mqh`、标准库 `<Trade\Trade.mqh>`（内部持有 `CTrade m_trade`）。

### 1.1 API

| 方法 | 说明 |
|---|---|
| `bool Init(const string symbol, long magic, int slippagePoints, int maxRetries)` | 校验品种可查询；`slippagePoints`/`maxRetries` 负数按 0 处理；依次调用 `m_trade.SetExpertMagicNumber((ulong)magic)`、`SetDeviationInPoints((ulong)slippagePoints)`、`SetAsyncMode(false)`、`SetTypeFillingBySymbol(symbol)`。 |
| `int CountPositions(const string symbol, long magic, int typeFilter) const` | 遍历 `PositionsTotal()`：每次 `PositionGetTicket(i)`（返回 0 则跳过）后读取 `POSITION_SYMBOL` / `POSITION_MAGIC` / `POSITION_TYPE`。`typeFilter = -1` 表示不限类型，否则精确匹配 `POSITION_TYPE`。 |
| `bool HasPosition(const string symbol, long magic, int typeFilter) const` | `CountPositions(...) > 0`。 |
| `double SumVolumeAll(long magic, int typeFilter) const` | 遍历所有品种的持仓，累加匹配 `POSITION_MAGIC`（及可选类型）的 `POSITION_VOLUME`；结果 `NormalizeDouble(..., 8)`。 |
| `int ClosePositions(const string symbol, long magic, int typeFilter, string &error)` | 平掉匹配的持仓，返回实际平掉的持仓数。**仅当函数结束时已无匹配持仓，`error` 才为空串**；否则 `error` 写明剩余数量以及最后一个失败的详情。 |
| `bool OpenMarket(const string symbol, int direction, double lots, double slDistance, double tpDistance, string &error, ulong &ticket)` | 带服务端 SL/TP 的市价开仓。`direction` 取 `SMCTREND_DIR_BUY`(1) / `SMCTREND_DIR_SELL`(-1)；`slDistance`/`tpDistance` 为价格距离（必须 > 0）。成功返回 true 且 `ticket = ResultOrder()>0 ? ResultOrder() : ResultDeal()`；失败返回 false、`ticket=0`、`error` 非空。 |

### 1.2 `ClosePositions` 细节

- 拒绝执行的情形：未初始化、`symbol` 为空、或传入的 `magic != m_magic`（**绝不平其它 magic 的持仓**）。
- 先快照所有匹配 ticket（`PositionGetTicket(i)` + 校验 `SYMBOL`/`MAGIC`/`TYPE`），再逐个处理，避免边遍历边平仓导致索引错位。
- 每个 ticket 调用前、每次重试前都用 `PositionSelectByTicket(ticket)` 复查：ticket 已不存在则跳过/认定已平；并重新校验 `POSITION_SYMBOL`/`POSITION_MAGIC`/`TYPE`，不匹配则跳过。
- 调用 `m_trade.PositionClose(ticket, (ulong)m_slippagePoints)`，读取 `ResultRetcode()`、`ResultRetcodeDescription()`、`ResultComment()`。**调用后以 `PositionSelectByTicket(ticket)` 是否仍存在为准**：不存在即计入 `closedCount`（即使 retcode 是 TIMEOUT 等非 DONE，只要 ticket 消失即视为成交/已平）；若 retcode 为 `DONE`/`DONE_PARTIAL` 但 ticket 仍在（部分平仓），不在本函数内重试，交由上层后续再平。
- 仅对 1.4 的可重试 retcode 重试，单 ticket 最多 `maxRetries` 次重试（总尝试 `1 + maxRetries` 次）；重试前非测试器模式 `Sleep(100)`。
- 结束时 `remaining = CountPositions(symbol, magic, typeFilter)`；`remaining == 0` 时 `error=""`，否则包含剩余数量与最后一个失败的 ticket/retcode/描述/comment。

### 1.3 `OpenMarket` 细节

- 入口校验：已初始化、`symbol` 非空、`direction ∈ {SMCTREND_DIR_BUY, SMCTREND_DIR_SELL}`、`lots>0`、`slDistance>0`、`tpDistance>0`、`digits` 可查询（0..8）。
- 每次尝试都重新 `SymbolInfoTick(symbol, tick)`（先 `ZeroMemory(tick)`），校验 bid/ask 有效且 > 0，否则立即失败（不重试）。
- `entry = Ask`（买）或 `Bid`（卖）；`sl = entry - slDistance`, `tp = entry + tpDistance`（卖方向相反）。SL/TP 用 `tickSize = SYMBOL_TRADE_TICK_SIZE`（不可用时退回 `SYMBOL_POINT`）按 `MathRound(price / tickSize) * tickSize` 对齐并对齐到 `digits` 位；校验：买 `0 < sl < entry < tp`，卖 `sl > entry > tp > 0`；不合法立即失败（不发送订单、不重试）。
- 调用 `m_trade.Buy(lots, symbol, 0.0, sl, tp, "SMCTrend")` 或 `Sell(...)`（价格为 0.0，由 CTrade 按当前 tick 市价执行）。
- **成功判定：`retcode ∈ {TRADE_RETCODE_DONE, TRADE_RETCODE_DONE_PARTIAL}` 且 `ResultDeal() > 0`**；`ticket = ResultOrder()`（>0 时）否则 `ResultDeal()`。
- 失败时 `error` 包含 `sent`、`retcode`、`ResultRetcodeDescription()`、`ResultComment()`、`deal`、`order`、`entry/sl/tp`；仅对 1.4 的可重试 retcode 重试，其余立即停止；重试前非测试器模式 `Sleep(100)`。最后一次失败的 `error` 返回给调用方。

### 1.4 重试策略（保守集合）

**开仓 `IsRetryableOpenRetcode(uint rc)`**：仅重试服务器已明确拒绝、请求确定未成交的瞬时错误：

| 常量 | 值 | 含义 |
|---|---|---|
| `TRADE_RETCODE_REQUOTE` | 10004 | 报价已变（Requote，instant execution 下请求被驳回） |
| `TRADE_RETCODE_PRICE_CHANGED` | 10020 | 价格已变（Prices changed，market execution 下请求被驳回） |
| `TRADE_RETCODE_PRICE_OFF` | 10021 | 无可用报价（There are no quotes to process the request） |
| `TRADE_RETCODE_TOO_MANY_REQUESTS` | 10024 | 请求过于频繁（Too many requests） |

**平仓 `IsRetryableCloseRetcode(uint rc)`**：在上述四项之外额外允许网络类不确定结果（按 ticket 平仓幂等，且重试前先确认 ticket 仍存在）：

| 常量 | 值 | 含义 |
|---|---|---|
| `TRADE_RETCODE_TIMEOUT` | 10012 | 请求超时（Request timed out） |
| `TRADE_RETCODE_CONNECTION` | 10031 | 无法连接交易服务器（No connection with trade server） |

`TIMEOUT` / `CONNECTION` **不在开仓重试集合内**：此时服务器可能已经成交，重发市价单有重复开仓风险，因此 `OpenMarket` 遇到它们立即失败并把错误交回上层。其余 retcode 一律不重试（例如 `INVALID_VOLUME`、`INVALID_PRICE`、`INVALID_STOPS`、`INVALID_FILL`、`TRADE_DISABLED`、`MARKET_CLOSED`、`NO_MONEY`、`SERVER_DISABLES_AT`、`CLIENT_DISABLES_AT`、`REJECT` 等）。重试是有限的（总尝试 `1 + maxRetries` 次，默认 `InpMaxRetries=3`）；`OpenMarket` 每次尝试都重新读 tick 并重算 SL/TP；重试间隔 `Sleep(100)` 仅在非测试器/非优化模式（`MQL_TESTER` 与 `MQL_OPTIMIZATION` 均为 0）下调用。

### 1.5 Filling 类型

- 仅在已检查安装版 `E:\ICMarkets MT5\MQL5\Include\Trade\Trade.mqh` 确认存在 `CTrade::SetTypeFillingBySymbol(const string symbol)` 后使用。其源码逻辑：读取 `SYMBOL_FILLING_MODE`，支持 `SYMBOL_FILLING_FOK` 则 `ORDER_FILLING_FOK`，否则支持 `SYMBOL_FILLING_IOC` 则 `ORDER_FILLING_IOC`，否则返回 false。
- 当 `SetTypeFillingBySymbol` 返回 false 且品种 `SYMBOL_TRADE_EXEMODE == SYMBOL_TRADE_EXECUTION_EXCHANGE`（交易所执行通常只支持 `ORDER_FILLING_RETURN`）时，显式 `m_trade.SetTypeFilling(ORDER_FILLING_RETURN)` 兜底；其它执行模式的回退由 `CTrade` 在发送前调用 `FillingCheck` 时按品种自动匹配（`ORDER_FILLING_RETURN` ↔ `SYMBOL_FILLING_RETURN`）。`SetTypeFillingBySymbol` 失败本身不导致 `Init` 失败。

---

## 2. `CInstanceLock`（`src/InstanceLock.mqh`）

对应 `STRATEGY_SPEC.md §6.5` 与 `ARCHITECTURE.md`。每账户+每品种的单实例锁，用终端 GlobalVariable 持久化（`GlobalVariable*` 在测试器内为独立环境，不影响真实终端）。

### 2.1 命名与存储

- 锁名前缀：`"SMCT_" + IntegerToString(login) + "_LOCK_" + symbol`（`Name()` 返回该名）。
- `m_tokenName = 锁名`：值为 double token；`0.0` 表示空闲哨兵；`0` 等价于被删除。
- `m_expiryName = m_tokenName + "T"`：值为 double 到期时间 = `TimeLocal()` epoch 秒 + `timeoutSeconds`。**所有实例都使用本地时间 `TimeLocal()`**（同一终端内一致；GV 仅在当前终端可见）。

### 2.2 Token

`MakeToken(avoidToken)` 生成小整数（≤ 约 42 bit，远小于 2^53，`double` 精确表示）：`((GetTickCount() & 0xFFFFFF) << 18) ^ ((ChartID() & 0x7FFFF) << 6) ^ (MathRand() & 0x3F)`，为 0 时取 1，并确保不等于 `avoidToken`（即被替换者的 token）。返回值类型为 `long`，每次比较均用 `(double)token` 精确比较。

### 2.3 `Init(symbol, accountLogin, timeoutSeconds, enabled)`

- `symbol==""` 返回 false；`timeoutSeconds < 3` 按 3 处理（防止过短租约抖动）。
- `MQL_TESTER` 或 `MQL_OPTIMIZATION` 为真时**强制禁用锁并把自身视为锁主**：`m_enabled=false, m_owner=true`，返回 true，不触碰 GV；`enabled=false` 同样禁用并返回 true。
- 启用时：`m_enabled=true`，`MathSrand((int)(GetTickCount() ^ (uint)ChartID() ^ (uint)MathRand()))` 初始化随机数，调用 `Heartbeat()` 立即尝试抢占，返回 `m_owner`：**true = 已持有锁；false = 锁已启用但被其它实例持有（观察者模式）**。主 EA 在返回 false 时告警并继续以观察者身份等待，不视为致命错误。
- 本类不负责定时器/kill-switch 频率；主 EA 在 `OnTick` 调用 `IsOwner()`、在 `OnTimer` 调用 `Heartbeat()`、在 `OnDeinit` 调用 `Release()`。

### 2.4 抢占（`TryClaim`）—— CAS，不覆盖有效锁

1. 读取 token GV；若不存在，尝试 `GlobalVariableSet(tokenName, 0.0)` 写入空闲哨兵；**写入失败即返回 false（不 claim 所有权）**。
2. 若当前 token != 0 且 expiry GV 存在且 `expiry > now`：锁被其它实例有效持有，直接返回 false，**只读观察，不写任何 GV**。
3. 写入 `expiry = now + timeoutSeconds`：**`GlobalVariableSet` 返回 0（失败）即返回 false，不 claim 所有权**。
4. `GlobalVariableSetOnCondition(tokenName, (double)newTok, curTok)` 原子 CAS：只有 token 仍等于读到的 `curTok`（空闲 0 或已过期者的 token）才替换成功；失败返回 false（别的实例抢先）。
5. CAS 成功后再 `GlobalVariableGet` 复核 token 仍等于 `newTok`，才置 `m_token=newTok, m_owner=true` 返回 true。

### 2.5 续期与所有权检查

- `Heartbeat()`：
  - 未初始化直接返回；锁禁用时恒 `m_owner=true`。
  - 若 `m_owner`：且 `m_token!=0` 且 token GV 当前值 == 自己的 token → 续期 `GlobalVariableSet(expiry, now+timeoutSeconds)`（本次写失败不立即放弃，保留旧 expiry，下次心跳重试；若旧 expiry 过期后被他实例 CAS 抢走，下次心跳 token 不再等于自己，即置 `m_owner=false`）。若 token 已不等于自己 → `m_owner=false`，落入观察者路径。
  - 非锁主（观察者）：调用 `TryClaim(now)`，仅在锁缺失/已过期时有机会 CAS 成为新锁主。
- `IsOwner()`：未初始化返回 false；禁用时恒返回 true；否则先 `Heartbeat()` 再返回 `m_owner`。因此每个 tick 调用都是安全的：锁主续期、观察者按空闲/过期尝试接管。
- 锁继承：若终端重启后 token 残留未过期，新 EA 会等待至 expiry 过期后自动接管，无需手工清理 GV。

### 2.6 `Release()`

仅当 `m_initialized && m_enabled && m_token != 0` 且 token GV 当前值 `== (double)m_token` 时：先 `GlobalVariableDel(expiryName)`，再复核 token 仍等于自己，才 `GlobalVariableDel(tokenName)`。随后 `m_owner=false, m_token=0, m_initialized=false`。**不会删除其它实例（token 不匹配）的 GV**；禁用/测试器模式不触碰 GV。

---

## 3. `CJournal`（`src/Journal.mqh`）

- `bool Init(long accountLogin, const string symbol, ENUM_TIMEFRAMES tf, bool enabled)`（四个参数，无默认值；`enabled=false` 时仅 Experts 日志，不调用 `FolderCreate`/`FileOpen`，不创建目录或文件）。重复 `Init` 时先 `Deinit()` 旧句柄。
- 每次 `Info(module, message)` / `Warn` / `Error` 都会 `PrintFormat("[SMCTrend][<level>][<module>] <message>")` 写入 Experts 日志（在文件禁用/失败时也照写）。
- `Trade(action, details)` 写 level=`TRADE`，CSV 的 module 列为 `action`，message 列为 `details`；Experts 行为 `[SMCTrend][TRADE][<action>] <details>`。
- CSV（仅 `enabled=true`）：
  - 路径：`Common\Files\SMCTrend\SMCTrend_<login>_<sanitized symbol>_<EnumToString(tf)>.csv`（即 `Terminal\Common\Files\SMCTrend\...`；`FilePath()` 返回相对 `Common\Files` 的路径）。文件名片段只保留字母/数字/`.`/`-`/`_`，其它字符替换为 `_`；`symbol` 为空/全被替换时用 `unknown`。
  - 打开：`FolderCreate("SMCTrend", FILE_COMMON)`（已存在返回 false，忽略）；`FileOpen(relPath, FILE_READ|FILE_WRITE|FILE_TXT|FILE_ANSI|FILE_COMMON|FILE_SHARE_READ, ';')`；`FileSeek(handle, 0, SEEK_END)` 到末尾追加。
  - 行格式（UTF-8 源码在 `FILE_ANSI` 下按系统代码页；分隔符 `;`，换行 CRLF）：`server_time;level;module;message`，`server_time` 为 `TimeCurrent()` 的 `YYYY.MM.DD HH:MM:SS`；`level ∈ {INFO, WARN, ERROR, TRADE}`。
  - 清理：消息与 module 中的 CR、LF、`;` 一律替换为空格，避免破坏列结构；Export 日志原文不做清理。
  - 新建文件（`FileSize==0`）先写表头 `server_time;level;module;message`；已有文件直接追加。每行 `FileWriteString(..., len)` 后 `FileFlush(handle)`。
  - 失败降级：`FolderCreate` 失败不单独处理；`FileOpen`、`FileSeek`、首次写表头或 `FileWriteString` 失败时，关闭句柄、置 `m_fileReady=false`，**只 `PrintFormat` 一次 WARN**，后续日志继续写 Experts、不再尝试文件、不再重复告警。`Init` 在文件打开失败时仍返回 true（不使主 EA 失败）。
- `Deinit()`：`FileFlush`（若就绪）、`FileClose`、清标志；析构函数调用 `Deinit()`。
- 并发：每个图表/品种/账户实例一个文件，`FILE_SHARE_READ` 允许外部工具只读打开；不跨实例共享句柄。

---

## 4. 与主 EA 的接口对照

主 EA `src/SMC_Trend_EA.mq5` 使用方式（由其它协作者编写，本模块仅按下列签名配合）：
- `g_exec.Init(_Symbol, InpMagicNumber, InpSlippagePoints, InpMaxRetries)`（返回 false 时主 EA 致命退出）；
- `g_exec.CountPositions(...)` / `HasPosition(...)` / `SumVolumeAll(...)` / `ClosePositions(symbol, magic, filter, err)` / `OpenMarket(...)`；
- `g_log.Init(login, _Symbol, _Period, InpEnableJournal)`；`g_log.Info/Warn/Error/Trade(module, message/action, details)`；`OnDeinit` 中 `g_log.Info("DEINIT", ...)` 后 `g_log.Deinit()`；
- `g_lock.Init(_Symbol, login, InpLockTimeoutSeconds, InpEnableChartLock)`（false 时主 EA 告警“will observe ownership”后继续）；`OnTick` → `g_lock.IsOwner()`；`OnTimer` → `g_lock.Heartbeat()`；`OnDeinit` → `g_lock.Release()`。

---

## 5. 验证与未决事项

- **草稿编译验证**：用 `tools/compile.ps1` 对独立草稿 `tmp/exec-dev-check/check_exec.mq5`（引入 `Types.mqh`、三个头文件并调用全部公开方法）编译通过：`Result: 0 errors, 0 warnings`（MetaEditor 5.0.0.6410，`dist\compile.log` 在草稿目录）。**整个主 EA 的联合编译与运行测试由集成方完成，本模块作者未运行主 EA 实盘/回测。** 上述 API（`CTrade::Buy/Sell/PositionClose/ResultRetcode/ResultRetcodeDescription/ResultComment/ResultDeal/ResultOrder/SetTypeFillingBySymbol/SetFilling/SetDeviationInPoints/SetAsyncMode/SetExpertMagicNumber`）已在安装版 `E:\ICMarkets MT5\MQL5\Include\Trade\Trade.mqh` 中核对存在。
- `SetTypeFillingBySymbol` 仅识别 FOK/IOC 标志；交易所执行（`SYMBOL_TRADE_EXECUTION_EXCHANGE`）在两者都不可用时用 `ORDER_FILLING_RETURN` 兜底（见 1.5）。实盘前建议在目标经纪商品种规格上确认 filling 模式。
- `OpenMarket` 对 `TIMEOUT`/`CONNECTION` 一律不重试，但仍存在“请求超时但服务器实际已成交、CTrade 返回 false 且 `ResultDeal()==0`”的固有边界情况：此时 EA 不会收到本单 ticket，也无法凭 retcode 判定成交；实盘若出现需人工核对持仓。`ClosePositions` 由于按 ticket 幂等重试，不受此影响（以 `PositionSelectByTicket` 是否仍存在为准）。
- 未做真实成交测试；`Journal` 的 CSV 使用 `FILE_ANSI`，非 ASCII 日志正文在中文 Windows 下按 ACP 936 写入（不会产生 UTF-8 中文）。
