# SMC Trend EA — 编译、单元测试与回测验证报告

- 报告日期：2026-12-28（Asia/Hong_Kong）
- 工具链：MetaEditor / MetaTrader 5 build 6410（X64 Regular，64-bit），MetaEditor 输出 `Result: 0 errors, 0 warnings`
- 目标平台：MetaTrader 5，Hedging 账户
- **总体结论：源码已通过编译与参考测试；v1.0.x 的保守默认在 USDJPY M1 上为明显负期望（无期望值模块时约 -32.88%，旧默认约 -98.96%）；v1.10 因“无最小样本 + E≤0 禁开仓”只成交 1 笔（-0.16%）；v1.11 引入最小样本 15 笔 + E≤0 小仓试探后成交 1,151 笔、期末 -10.08%，规则可连续运行但策略仍为负期望。不可据此认为策略已盈利或可直接用于真实资金。**

> **2026-12-29 杠杆口径修正：** 本文历史章节中“请求 1:1000、报告显示 1:500（模拟账户/测试器上限）”的表述，根因已查明为旧版 `tools/run_tester.ps1` 把 `Leverage=1000` 作为裸整数写入 `tester.ini`，被 MT5 Strategy Tester 忽略并回退 1:500，并非经纪商/平台上限。现已改为写入 `Leverage=1:1000`；修复后的 `p2a_leverage_probe` 复核（2026.12.29）报告与日志均为真实 1:1000，结果仍为 1,151 笔、净 -100.84 USD、PF 0.68。历史章节保留当时记录，当前口径以本注记与 [P2A 归因报告](P2A_ATTRIBUTION_REPORT.md) §1.1 为准。

---

## 1. 构建与单元测试（已执行）

| 项目 | 结果 | 证据 |
|---|---|---|
| 主 EA 编译（最新 v1.11） | **通过**：`0 errors, 0 warnings`，生成 `dist/SMC_Trend_EA.ex5`（140,092 bytes） | `dist/compile.log`（v1.11 文档同步前重编译） |
| SuperTrend/信号参考测试 | **通过**：13 passed, 0 failed, 13 total | `tests/test_signal_reference.py`（v1.11 重跑） |
| SMC 参考测试 | **通过**：Ran 54 tests, OK | `tests/test_smc_reference.py`（v1.11 重跑） |
| 编译方式 | `powershell -NoProfile -ExecutionPolicy Bypass -File tools/compile.ps1 -MaxAttempts 40`（第 2 次尝试成功；首次为环境启动崩溃，非源码错误） | 构建日志 |

说明：Python 参考测试验证的是参考实现与方法论规则（SuperTrend 棘轮、状态机、SMC 结构/区域算法），不是 MQL5 二进制的实盘执行测试。

---

## 2. 第一次有完整成交的 USDJPY M1 回测（旧默认参数）

### 2.1 环境与数据

| 项目 | 值 |
|---|---|
| 执行方式 | 隔离的 Portable 沙箱终端 + Strategy Tester（`tools/run_tester.ps1`），不触碰用户 MT5 安装目录 |
| 品种 / 周期 | USDJPY / M1 |
| 回测区间 | 2026.09.01 — 2026.12.20（约 3.7 个月） |
| 建模方式 | Model 1（1 分钟 OHLC，非真实 tick） |
| 初始入金 | 1,000.00 USD |
| 请求杠杆 / 报告实际杠杆 | 1:1000 / **1:500**（报告按经纪商上限显示） |
| 历史质量 | 100% |
| 历史缓存 | 619,512 bars（2025.01.02 — 2026.08.31）；测试时生成 113,563 bars / 447,388 ticks |
| 成交笔数 | **2,072**（BUY 1,143，SELL 929） |
| 原始报告 | `tmp/mq5build/runs/baseline_m1/smc_tester_report.htm`（工作区临时目录，不随仓库发布） |

### 2.2 旧默认参数（本次回测实际使用）

`InpEntryMode=ENTRY_SETUP_EDGE(1)`；`InpSlMode=SL_MODE_ATR_MULTIPLIER(0)`，`InpSlAtrMultiplier=1.5`；`InpSlFixedPoints=150`（当时未生效）；`InpTpMode=TP_MODE_RR_RATIO(0)`，`InpTpRiskReward=2.0`；`InpRiskMode=RISK_MODE_PERCENT_EQUITY`，`InpRiskPercent=0.5`；`InpMaxPositionsPerSymbol=3`；`InpStAtrPeriod=10`，`InpStMultiplier=3.0`；EMA 20/50；HTF 关闭；SMC 关闭；点差过滤开启（20 points）；日亏损限制 15%，不强平；Magic 20261228。

### 2.3 结果（原始报告数值）

| 指标 | 数值 |
|---|---|
| 总净盈利 | **-989.56 USD（约 -98.96%）** |
| 期末结余 | **10.44 USD** |
| 总盈利 / 总亏损 | 1,393.19 / -2,382.75 |
| 盈利因子 | **0.58** |
| 预期收益（每笔） | -0.48 USD |
| 最大结余回撤 / 最大净值回撤 | 996.10 / 996.10（**98.96%**） |
| 恢复因子 / 夏普 | -0.99 / -5.00 |
| 交易总数 | 2,072（BUY 1,143；SELL 929） |
| 盈利交易 / 亏损交易 | 638（**30.79%**）/ 1,434（69.21%） |
| 最大单笔盈利 / 亏损 | 8.70 / -6.94 |
| 平均单笔盈利 / 亏损 | 2.18 / -1.35 |
| 最大连续盈利 / 亏损 | 8 笔（+58.49）/ 17 笔（-105.39） |
| 平均持仓时间 | 0:08:33（最短 0:00:20，最长 2:35:00） |

### 2.4 根因分析（来自原始交易日志与报告）

1. **手数与风险计算本身不是主因。** 首笔 BUY 0.39 lots：`risk=4.88 USD`（约当前权益的 0.5%），`slDist=0.020`；按最终止损距离反推的手数基本围绕 0.5% 风险预算。余额缩水后手数随之下降，最后阶段多笔只有 0.01 lots，并在资金不足时记录 `below_min_lot` 跳过（日志汇总跳过 BUY 2,389 次、SELL 2,274 次，含多种跳过原因）。这说明盈亏与仓位缩放链路在工作，爆仓来自策略与默认止损过窄。
2. **ATR×1.5 在 M1 上止损过窄。** 2,072 笔开仓的初始 SL 距离：最小 0.003、**中位数 0.033（约 3.3 pips）**、均值 0.0363、最大 0.255；TP 距离中位数约 0.065（6.5 pips）。如此窄的止损使正常点差与 M1 噪声就能频繁触发止损。
3. **胜率低于盈亏平衡线。** 旧结果胜率 30.79%，平均盈利/亏损比约 2.18/1.35 ≈ 1.61（费用、点差、执行滑点已吃掉部分 2R 设计）。在 1.61 的赔率下盈亏平衡胜率约为 38.3%，实际 30.79% 导致长期负期望；2,072 笔的高频交易把负期望迅速放大为接近清零。
4. **EA 平仓只占少数。** 日志中由 EA 主动反向平仓 123 笔（70 笔空头信号平多、53 笔多头信号平空）；其余离场为服务端 SL/TP 成交，说明大部分亏损来自过窄止损被打掉，而非趋势反转离场逻辑失效。
5. **日亏损保护触发但无法阻止长期负期望。** 日志有 43 条日亏损保护触发/阻断记录；它只能暂停当日新开仓，无法阻止下一交易日继续按负期望消耗本金。
6. **日志无运行时 `[ERROR]`**；有 4,191 条 `[WARN]`（风险拒绝、跳过、日志 CSV `err=5022` 等）。CSV 日志在沙箱公共目录不可写，仅影响 CSV 落盘，不影响 Experts 日志与交易。

结论：这是**默认参数层面的严重回撤（策略设计/默认止损与 M1 噪声不匹配）**，而不是下单方向、手数或 SL/TP 传参的代码错误。旧默认配置不适合作为实盘或发布默认。

---

## 3. 旧默认的 EURUSD M15 冒烟回测（早期，小样本）

在正式 USDJPY 基线之前，构建阶段做过一次 EURUSD M15 短窗口冒烟（2026.12.01—2026.12.19，Model 1，入金 10,000 USD，杠杆 1:500）：84 笔交易，盈利交易 32.14%，净亏损 -575.67 USD（结余 9,424.33），盈利因子 0.81，最大净值回撤 13.38%；84 次开仓、0 条 `[ERROR]`，验证了 EA 能在 Strategy Tester 中运行并产生交易。该样本很短，且同样使用旧默认（EDGE+ATR 1.5），仅作执行链路冒烟，不构成策略验证。详见 `docs/BUILD.md` §3。

---

## 4. v1.0.0 的响应性调整（已改代码并重编译，回测未完成）

根据 2.4 的证据，发布前将源码默认值与两份 USDJPY 预设调整为：

| 参数 | 旧默认 | v1.0.0 新默认 | 理由 |
|---|---|---|---|
| `InpEntryMode` | `ENTRY_SETUP_EDGE(1)` | **`ENTRY_FLIP_ONLY(0)`** | 只在 SuperTrend 翻转且过滤器满足时入场，关闭同趋势重复加仓，降低高频成本暴露 |
| `InpSlMode` | `SL_MODE_ATR_MULTIPLIER(0)` | **`SL_MODE_FIXED_POINTS(1)`** | USDJPY M1 固定 150 points（15 pips）止损，避免 3 pips 级别噪声止损 |
| `InpSlFixedPoints` / `InpSlAtrMultiplier` | 150 / 1.5 | 150 / 1.5（ATR 参数保留为切换回 ATR 模式时使用） | 保持 |
| `InpTpMode` / `InpTpRiskReward` | RR / 2.0 | RR / 2.0 | 止损 150 points 时 TP 300 points（1:2） |
| 其余 | — | 不变 | 风险 0.5%、最多 3 笔（翻转模式实际每次趋势 1 笔）、日亏损 15%、点差 20 points、SMC/HTF 关闭 |

变更后已重新编译（`0 errors, 0 warnings`）并重跑全部单元测试（13 + 54 通过）。**新默认尚未取得任何有效回测结果。** 计划验证的对照实验（`.set` 位于工作区临时目录 `tmp/mq5build/exp/`）为：

- **A_flip_atr**：仅把入场改为 `ENTRY_FLIP_ONLY`，SL 仍为 ATR×1.5；
- **B_edge_fixed150**：保持 `ENTRY_SETUP_EDGE`，SL 改为固定 150 points；
- **C_flip_fixed150**：同时改为翻转入场 + 固定 150 points（即 v1.0.0 新默认）。

### 4.1 当前验证阻塞

2026-12-28 20:30—21:10 之间，本地隔离 Strategy Tester 环境出现持续不稳定：

- `terminal64.exe` / `metatester64.exe` build 6410 在本机启动阶段间歇/持续崩溃，Windows 事件日志为 `Exception code 0x80000004`（应用错误，偏移 `0x14522d0`）；同一二进制此前仅偶发成功（20:27 EURUSD、20:40 USDJPY 各成功一次）。
- 成功启动时又多次出现 `Core 01: tester agent authorization error`（终端本地 127.0.0.1:3000 Agent 启动后认证失败）；预先启动的 `MetaTester 5 Agents Manager` 显示 `initialization finished` 但未监听端口，未能解决。
- 预置 Manager、重置 Agent 注册、重试启动、更换沙盒副本等办法均未稳定复现成功；一次残留的沙盒 `terminal64.exe`（PID 18280）进入无命令行/无法终止状态，进一步阻塞后续并行尝试（工具脚本新增 `-IgnoreUnreadableTerminal` 仅供沙盒排障）。
- `C_flip_fixed150` 在第 2 次启动时终端曾输出"automatic testing finished"并落地了 `smc_exp.htm`，但该报告为 0 交易、0 入金、1970 年空壳；对应 39.8 MB 的测试日志以 `tester agent authorization error` 结束，**不是有效回测**。
- 因此 A/B/C 三个对照实验均**未能**产生有效报告。
- 后续又尝试了 WMI 启动、`/portable`、独立沙箱副本、等待 15–40 秒、重新用 `metaeditor64 /compile` 构建 EX5 等方式，结果仍是进程在启动阶段退出（事件日志异常码 `0x80000004`）或卡在无窗口/无日志的残留进程。至报告更新时，测试沙箱中残留多个无法终止的 `terminal64.exe` / `metaeditor64.exe` 进程；建议重启 Windows 后在干净会话中重试，并只启动一个 Tester 实例。

### 4.2 未完成的验证（必须如实告知）

- [ ] v1.0.0 新默认（C_flip_fixed150）的 USDJPY M1 2026.09—2026.12 回测
- [ ] USDJPY M5 回测
- [ ] 真实 tick / 真实点差 / 佣金 / 隔夜利息成本下的回测（本次仅 Model 1 OHLC）
- [ ] 更长样本与样本外（walk-forward）验证
- [ ] HTF 过滤、SMC BASIC/STRICT、点差过滤、EMA 反向平仓、日亏损强平、固定手数模式等开关的专项测试
- [ ] 模拟盘/实盘前向观察
- [ ] 调参与稳健性检验（不应在未通过样本外前宣称任何收益）

---

## 5. 离线逐 tick 近似模拟（非 MT5 回测报告，仅作方向性参考）

为在本地 MT5 Strategy Tester 启动不稳定的情况下获得新默认参数的早期证据，工作区临时目录 `tmp/mq5build/sim_core.py` 实现了一个独立的 Python 近似模拟器（不进仓库、不是 MQL5 官方 Tester 的替代品）。它读取 hcc 的 2026 年 USDJPY M1 K 线，自行计算全历史标准 EMA(20/50) 与 SuperTrend(10,3,HL2)，在每个 M1 bar 内按 O→L/H→C 构造 4 个路径 tick（用于近似触发服务端 SL/TP），并模拟：服务端止损/止盈成交、SuperTrend 翻转平反向仓、点差过滤、0.5% 净值风险手数、0.01 手步长、最小手数拒单、$3.5/手/边的往返佣金、15% 日亏损闸门、最多 3 笔持仓。未模拟隔夜利息、滑点、真实 tick 微观路径与保证金追缴；所有结果都不应视为真实可成交收益。

### 5.1 数据与交叉验证的限制

- **hcc 日线午夜数据异常**：本机 hcc 中每个交易日 00:00（服务器时间）都出现一根振幅几十到数百 pip、spread=0 的异常 M1 bar，随后 00:01–00:59 的 spread 恒为 62 points。用 EA 日志的 113,563 条 SIGNAL 交叉核对离线指标：hour 0 的 SuperTrend 失配 1,570/1,577 条、EMA 失配 688/788 条；01:05 后信号基本一致。因此离线模拟在新开仓时跳过 server hour 0（EA 自身的 20 points 点差过滤在实盘数据中也会阻止这些 bar 开仓），退出仍正常处理。该跳过无法复原 hour 0 的真实路径。
- **与旧默认 MT5 报告的交叉核对**：旧默认（EDGE + ATR×1.5 + RR2 + 0.5% 风险）离线回放得到期末余额 10.59 USD、开仓 2,156 笔、佣金 942.08 USD；真实 MT5 报告为 10.44 USD、2,072 笔、佣金 896.62 USD（MT5 还含 -2.41 USD 隔夜利息；不含 swap 的余额约 12.85 USD）。差异来自 hcc bar spread 与 tester tick spread 在部分 bar 相差 1 point 导致成交价/触发路径偏移、hour 0 数据被跳过、日亏损闸门状态差异以及 swap 未计入。核心成交/SL/TP/风险链路数量级一致，但**不是逐笔完全一致**，只能作为方向性估算。

### 5.2 新默认及对照配置（USDJPY M1，2026.09.01–2026.12.18，初始 1,000 USD）

| 配置 | 入场/止损 | 开仓数 | 期末余额 USD | 收益率 | 最大净值回撤 | 说明 |
|---|---|---:|---:|---:|---:|---|
| C（v1.0.0 新默认） | FLIP_ONLY / 固定 150 points / RR2 / 0.5% 风险 | 1,174 | 670.32 | **-32.97%** | **35.88%** | 平仓原因：ST_REVERSE 1,073、SL 42、TP 59 |
| A | FLIP_ONLY / ATR×1.5 / RR2 / 0.5% | 1,168 | 59.03 | -94.10% | 94.10% | 窄 ATR 止损仍被 M1 噪声频繁打掉 |
| B | EDGE / 固定 150 points / RR2 / 0.5% | 4,387 | 184.63 | -81.54% | 83.46% | 同趋势重复入场导致更高换手 |

说明：这些都是 Python 近似模拟，**不是 MT5 Strategy Tester 报告**，不能作为“已通过回测”的依据；B 的 4,387 笔中包含大量 `max_positions` 拒单与资金缩水后的最小手数拒单。C 的 1,174 笔中绝大多数由 SuperTrend 反向翻转平仓，说明固定 150 points 的宽止损只是把亏损从“窄止损被打掉”转移到“频繁翻转来回止损 + 佣金与点差成本”。

### 5.3 时间周期敏感性（同一近似模拟器，C 默认参数）

| 周期 | K 线数 | 开仓数 | 期末余额 USD | 收益率 | 最大净值回撤 |
|---|---:|---:|---:|---:|---:|
| M1 | 367,184 | 1,174 | 670.32 | -32.97% | 35.88% |
| M5 | 73,528 | 192 | 888.97 | -11.10% | 13.02% |
| M15 | 24,518 | 75 | 895.00 | -10.50% | 14.67% |
| M30 | 12,262 | 34 | 1,025.88 | +2.59% | 3.76% |
| H1 | 6,134 | 19 | 1,017.33 | +1.73% | 4.71% |

M30/H1 样本仅 34/19 笔，不具统计显著性，且超出本项目确认的 M1/M5 目标周期，不能据此宣称策略有效。M1/M5 的模拟结果为负，说明现有默认参数（FLIP_ONLY + 固定 150 points + RR2 + ST(10,3) 在每次翻转即离场）在用户目标周期上很可能仍是负期望。

### 5.4 结论与下一步

- **v1.0.0 默认不是已验证的盈利策略**；M1/M5 的离线估算更支持“先不要用于真实资金”，与 README 的预发布警告一致。
- 仍需在干净重启后的本机环境中用 MT5 Strategy Tester 完成 C/A/B 的真实成本回测（含点差、佣金、隔夜利息、真实 tick），本报告不会把离线估算冒充为 MT5 结果。
- 后续若要让策略具备可验证的正期望，需要针对 M1/M5 的高翻转频率做独立的样本内/样本外研究（例如更长周期或更低频率的趋势过滤、按波动率设定退出、减少每次翻转都入场/离场的换手、控制点差与佣金），而不是继续微调单一参数。

---

## 6. v1.10 期望值自适应风险模块与回测（历史记录，规则已被 v1.11 修订）

### 6.1 需求确认（用户 m01610）

| 问题 | 用户决定 | 实现 |
|---|---|---|
| 账户杠杆 | 实际为 **1:1000 原始点差**账号；回测以此为条件 | 回测请求 `-Leverage 1000`；沙盒报告实际显示 1:500，见下 |
| 期望值估计 | 以助理建议为准 | `E[R] = 全部已平仓交易的净 R 均值`，`R = 净盈亏（含手续费/隔夜利息）/ 开仓时计划止损风险金额` |
| 观察窗口 / 最小样本 | **不设限制** | 使用全部已平仓交易，不设滚动窗口、不设最小笔数 |
| 期望值 ≤ 0 | **禁止开新仓** | `g_sizer.EntryAllowed()` 为 false 时 `TryEnter` 直接跳过；平仓、止损止盈、反向持仓管理不受影响 |
| 放大上限 | **保证金占用不超过 35%** | 新增 `InpMaxMarginUsagePct=35.0`；本 EA 全部持仓 `OrderCalcMargin` 之和 + 拟开仓保证金 ≤ 净值 × 35%，超过则按步长缩减手数，低于最小手数则拒单 |

实现文件：新增 `src/ExpectancySizer.mqh`；修改 `src/Types.mqh`、`src/Inputs.mqh`、`src/RiskManager.mqh`、`src/TradeExecutor.mqh`、`src/SMC_Trend_EA.mq5`、`presets/USDJPY_M1.set`、`presets/USDJPY_M5.set`、README 与 PARAMETERS。版本号升为 `1.10`。

### 6.2 编译

`powershell -NoProfile -ExecutionPolicy Bypass -File tools/compile.ps1`：**0 errors, 0 warnings**，`dist/SMC_Trend_EA.ex5` = **137,382 bytes**。

### 6.3 回测条件

| 项目 | 值 |
|---|---|
| 执行方式 | 隔离 Portable 沙盒 + Strategy Tester（`tools/run_tester.ps1`，沙盒 `tmp/mq5build/tester_sandbox_exp`） |
| 品种 / 周期 | USDJPY / M1 |
| 区间 | 2026.09.01 — 2026.12.20 |
| 建模 | Model 1（1 分钟 OHLC，非真实 tick） |
| 初始资金 | 1,000.00 USD |
| 杠杆 | 请求 **1:1000**；报告显示 **1:500**（沙盒经纪商上限；与用户实盘 1:1000 的差异需在真实环境复核） |
| 参数 | EA 默认参数（`FLIP_ONLY`、固定 150 points SL、RR 2.0、基础风险 0.5%、`InpUseExpectancySizing=true`、`InpMaxMarginUsagePct=35.0`），Magic 20261228，HTF/SMC 关闭 |
| 数据量 / 耗时 | 113,563 根 M1 K 线、447,388 ticks；沙盒终端 10.61s，测试器内部 1.8s；历史质量 100% |
| 产物 | `tmp/mq5build/runs/r4_expectancy_m1/smc_tester_report.htm`、`smc_tester_report.png`、`20261228.log` |

### 6.4 结果（MT5 报告）

| 指标 | 数值 |
|---|---:|
| 期末结余 | **998.42 USD** |
| 总净盈利 | **-1.58 USD（-0.16%）** |
| 最大净值回撤 | 1.58 USD（0.16%） |
| 盈利因子 | 0.00（无盈利交易） |
| 交易总数 | **1 笔**（0 盈 / 1 亏） |
| 最大单笔亏损 | -1.40 USD（按成交明细净额 -1.58 含手续费） |
| 平均持仓时间 | 0:10:00 |
| 夏普 / 恢复因子 | -1.68 / -1.00 |
| 运行时错误 | 0 条 `[ERROR]`；2 条 `[WARN]` 均为测试器公共目录 CSV 权限 `err=5022`（自动降级为 Experts 日志，不影响交易） |

### 6.5 关键日志证据

- `2026.09.01 05:29 [OPEN] dir=SELL lots=0.05 risk=4.69 sl=159.91900 tp=159.46900 slDist=0.15000 tpDist=0.30000 spread=1 ticket=2`；`[RISK] effectiveRiskPct=0.500% | E=0.0000R n=0 | ownMargin=0.00 cap=35.0% equity=1000.00`（无历史 → 中性 1.0 倍基础风险）。
- `2026.09.01 05:39 [CLOSE] reason=SuperTrend bullish type=SELL closed=1`；`[EXPECTANCY] realized id=2 net=-1.58 risk=4.69 R=-0.3366 | n=1 E=-0.3366R`。
- 同一时刻：`state n=1 sumR=-0.3366 E=-0.3366R | entries=blocked | multiplier=0.0000`；后续所有新信号输出 `[ENTRY] SKIP BUY: expectancy_non_positive E=-0.3366R n=1`，EA 不再开仓。测试结束时 `final balance 998.42 USD`。

### 6.6 结论与重要风险（实盘前必须决定）

1. **代码按用户确认的规则工作**：全历史 E[R] 均值、无窗口/最小样本、E≤0 禁止新开仓、E>0 按 E 缩放百分比风险、35% 保证金上限已接入并编译通过；保证金上限在本次回测中因手数很小未成为约束。
2. **该规则存在“吸收态”**：无最小样本时，第一笔亏损就会让 E<0 并禁止所有新开仓；而不再开仓意味着 E 永远无法被更新/恢复。本次 3.7 个月回测即因此只成交 1 笔、期末 -0.16%，**不是策略转正，而是停止交易**。实盘开启 `InpUseExpectancySizing=true` 后，状态还会持久化到 `Common\Files\SMCTrend\expectancy_<login>_<symbol>_<magic>.dat`，重启也不会解除阻断，必须人工删除状态文件或修改规则。
3. **修复建议（未擅自改动，需用户确认）**：至少引入“最小样本数（如 ≥20/30 笔）才允许按 E 调整或阻断”、基于滚动窗口的 E、以及“冻结后定时/手动复位”机制；如果希望禁止负期望同时保持可恢复性，可考虑冻结期间用模拟跟踪（paper）更新 E 或由用户明确设定试探仓规则。这些均会改变本次“已确认”的规则，因此当前版本未实现。
4. **杠杆差异**：请求 1:1000，但沙盒报告显示 1:500；用户实盘为 1:1000，实际保证金占用会更低，需在真实 1:1000 环境重新验证（本次 35% 上限未被触发）。
5. 本次仍为 Model 1（非真实 tick）的 3.7 个月样本，且只成交 1 笔，**不构成策略有效或盈利验证**。

---

## 7. v1.11 最小样本（15 笔）与 E≤0 小仓试探修订（已执行）

### 7.1 需求与设计决定（用户 m01797）

用户要求：满 15 笔已平仓交易后才允许根据 `E[R]` 禁止新开仓或调整仓位；满样本后 `E≤0` 时允许小仓试探或模拟跟踪，以便重新积累样本；除大版本更新或用户提出要求外不推送 GitHub。

本版选择**真实小仓试探**而不是纯模拟跟踪：试探仓按 `InpExpectancyProbeRiskPct`（默认 0.10% 净值）下单、每品种同时仅 1 笔，产生真实的已平仓样本，使 `E[R]` 可以继续更新并自动回到 scaled 模式；仅平仓管理不受影响。规则细节见 [RISK_IMPLEMENTATION.md §8](RISK_IMPLEMENTATION.md)。

### 7.2 代码改动

- `src/Inputs.mqh`：新增 `InpExpectancyMinSamples=15`、`InpExpectancyProbeRiskPct=0.10`（输入共 61 个）；更新 `InpUseExpectancySizing` 说明。
- `src/ExpectancySizer.mqh`：`Init()` 增加 `minSamples` 参数；新增 `MinSamples()`、`ModeName()`（off/neutral/warming_up/scaled/probe/invalid）、`IsProbe()`；`EntryAllowed()` 在样本未满时放行、满样本后 `E≤0` 以 probe 放行；`RiskMultiplier()` 在未启用/未满样本时为 1.0、满样本 `E≤0` 时为 0、`E>0` 时为 `E`。
- `src/Types.mqh` + `src/RiskManager.mqh`：`SizingSpec.allowMinLotOverRisk`；风险预算取整后低于最小手数时，仅在启用保底且通过后续手数/保证金检查时使用最小手数，否则仍返回 `below_min_lot`。
- `src/SMC_Trend_EA.mq5`：版本号 `1.11`；`ValidateInputs()` 校验新参数；`OnInit()` 把最小样本传给 Sizer；`SyncExpectancy()` 日志增加 `mode` 与 `n/minSamples`；`TryEnter()` 实现 probe（每品种仅 1 笔；试探风险取 `min(InpRiskPercent, InpExpectancyProbeRiskPct)`；固定手数模式亦按试探百分比计算）、scaled/满样本时启用 `allowMinLotOverRisk` 防止目标风险过小导致最小手数拒单而再次卡死；`[RISK]` 日志增加 `targetRiskPct`、`actualRiskPct`、`mode`、`n/minSamples`。
- `presets/USDJPY_M1.set`、`presets/USDJPY_M5.set`：加入两个新参数。
- 文档：README、PARAMETERS、RISK_IMPLEMENTATION、本报告同步为 v1.11。

### 7.3 编译与参考测试（已执行）

- 编译：`powershell -NoProfile -ExecutionPolicy Bypass -File tools/compile.ps1` → **0 errors, 0 warnings**；最新重编译产物 `dist/SMC_Trend_EA.ex5` = **140,092 bytes**。
- `python tests/test_signal_reference.py` → **13 passed, 0 failed**。
- `python tests/test_smc_reference.py` → **Ran 54 tests, OK**。
- 说明：参考测试验证信号/SMC 参考实现；期望值 Sizer 与最小手数保底通过真实 MT5 编译与回测日志验证（未新增 Python 单测）。

### 7.4 回测条件（最终采用 `r5_expectancy_v111b`）

| 项目 | 值 |
|---|---|
| 品种 / 周期 | USDJPY / M1 |
| 区间 | 2026.09.01 — 2026.12.20 |
| 建模 | Model 1（1 分钟 OHLC，非真实 tick） |
| 初始资金 | 1,000.00 USD |
| 杠杆 | 原始 v1.11 运行因旧 runner 参数格式被测试器回退为 1:500；修正 runner 后 `p2a_leverage_probe` 已复核真实 **1:1000**（1,151 笔、-100.84 USD、PF 0.68，结果一致） |
| 参数 | `-SetFile presets\USDJPY_M1.set`：默认参数（翻转模式、固定 150 points SL、RR 2.0、基础风险 0.5%、最小样本 15、试探风险 0.10%、35% 保证金上限、HTF/SMC 关闭） |
| 数据量 / 耗时 | 113,563 根 M1 K 线、447,388 ticks；测试器内部 1.841s；历史质量 100% |
| 结果目录 | `tmp/mq5build/runs/r5_expectancy_v111b/`（报告 `smc_tester_report.htm`、`20261228.log`；分析脚本 `tmp/mq5build/analyze_v111.py` 取最后一次 `initialized n=0/15` 之后为本轮） |

### 7.5 回测结果（MT5 报告）

| 指标 | 数值 |
|---|---:|
| 期末余额 | **899.23 USD** |
| 总净盈利 | **-100.77 USD（-10.08%）** |
| 最大净值回撤 | 105.66 USD（10.52%） |
| 盈利因子 | 0.68 |
| 预期收益（Expected Payoff） | -0.09 |
| 恢复因子 / 夏普比率 | -0.95 / -5.00 |
| 交易总数 | **1,151**（盈利 366 / 31.80%，亏损 785 / 68.20%） |
| 最大单笔盈利 / 亏损 | 2.54 / -1.62 |
| 平均盈利 / 平均亏损 | 0.58 / 0.34 |
| 平均持仓时间 | 0:28:19 |
| 运行时错误 | 日志 `[ERROR]` **0 条**；`[WARN]` **0 条** |

### 7.6 日志证据与模式演化

- 本轮日志统计：`[TRADE][OPEN]` 1,151 笔，`realized` 1,151 笔；按入场模式：probe **911** + scaled **225** + warming_up **14** + neutral **1** = 1,151；`[ENTRY] SKIP` 仅剩点差过滤 87 条，`below_min_lot` 与 `expectancy_non_positive` 均为 **0**。
- 样本积累期：前 15 笔按基础风险 0.5% 成交（如首笔 SELL `lots=0.05 risk=4.69`，`n=0/15 mode=neutral`，日志为 `mode=warming_up` 时同样使用基础风险）。
- 满 15 笔：`n=15 E=-0.0856R mode=probe` → 自动切换真实小仓试探，典型日志 `lots=0.01 riskMoney=0.94 actualRiskPct=0.094% targetRiskPct=0.100% mode=probe n=15/15`。
- `n=23`：`E=+0.0360R mode=scaled`，目标风险 0.018%（0.5%×0.036）低于最小手数所需风险，保底后仍以最小手数 0.01 lot 成交（riskMoney 0.94，`actualRiskPct=0.094%`，远高于 target 0.018%）；`n=28 E=-0.0069R` 回到 probe；`n=37 E=+0.0461R` 再次 scaled；`n=93 E=-0.0013R` 回到 probe……全程模式切换 26 次（含初始状态）；结束时 `n=1151 E=-0.0885R mode=probe`。规则能持续开仓/积累样本，吸收态已消除。
- 第一轮 `r5_expectancy_v111`（保底前）：`n=23 E=+0.036R` 进入 scaled 后目标风险 0.018%，因未启用最小手数保底出现 `below_min_lot` 拒单 **1,128 次**，`E` 停在 0.036R；增加“满样本 scaled 模式启用 `allowMinLotOverRisk`”后重跑得到最终 `r5_expectancy_v111b`。

### 7.7 结论与未解决风险

1. **规则按用户要求工作**：前 15 笔只积累样本；满样本后 `E≤0` 仅小仓试探（每品种 1 笔）、`E>0` 按 `E[R]` 缩放风险，样本可持续积累，不再出现 v1.10 的永久停止交易。
2. **仍为负期望，不是盈利策略**：最终 -10.08%，亏损交易占 68.20%；相较无期望值模块基线 -32.88% 亏损收窄，但 v1.10 的 -0.16% 仅因只成交 1 笔，不能视为改进。绝不可据此认为可实盘获利。
3. **最小手数保底会放大实际风险**：`E>0` 很小时目标风险百分比可能极低（如 0.018%），但 0.01 手的最小手数对应 0.094% 实际风险；本版为保持样本积累允许该偏差，日志已披露实际风险。
4. **杠杆口径**：原始 v1.11 运行的 1:500 记录来自旧 runner 写裸 `Leverage=1000` 被测试器回退，并非平台上限；已修正为 `Leverage=1:1000` 并用 `p2a_leverage_probe` 在真实 1:1000 下复核，结果一致（1,151 笔、-100.84 USD、PF 0.68）。后续仓位/保证金相关改动仍需单独验证真实点差与手续费。
5. 回测仍为 3.7 个月 Model 1（非真实 tick）、单次参数结果，不构成样本外验证。v1.11 已推送 GitHub；2023–2026 更大样本归因见 [docs/P2A_ATTRIBUTION_REPORT.md](P2A_ATTRIBUTION_REPORT.md)（四年均亏损，无正期望候选）。

---

## 8. 复现提示

- 编译：`powershell -NoProfile -ExecutionPolicy Bypass -File tools/compile.ps1 -MaxAttempts 40`
- 单元测试：`python tests/test_signal_reference.py`、`python tests/test_smc_reference.py`
- 沙盒回测（已用 `-SetFile` 成功验证 v1.11）：`powershell -NoProfile -ExecutionPolicy Bypass -File tools/run_tester.ps1 -Symbol USDJPY -Period M1 -FromDate 2026.09.01 -ToDate 2026.12.20 -Model 1 -Deposit 1000 -Currency USD -Leverage 1000 -SetFile presets\USDJPY_M1.set -SandboxDir <工作区>/tmp/mq5build/tester_sandbox_exp -ResultDir <工作区>/tmp/mq5build/runs/<name> -IgnoreUnreadableTerminal`
- 沙盒只用于策略测试，不向经纪商发送实盘/模拟订单；运行前必须关闭所有真实 `terminal64.exe`。

*本文档不构成投资建议。回测结果（无论盈亏）不代表未来表现；外汇与差价合约交易可能导致本金全部损失。*
