# SMC Trend EA — 编译、单元测试与回测验证报告

- 报告日期：2026-12-28（Asia/Hong_Kong）
- 工具链：MetaEditor / MetaTrader 5 build 6410（X64 Regular，64-bit），MetaEditor 输出 `Result: 0 errors, 0 warnings`
- 目标平台：MetaTrader 5，Hedging 账户
- **总体结论：源码已通过编译与静态/单元测试；v1.0.0 的保守默认参数尚未完成回测验证，不可直接用于真实资金。**

---

## 1. 构建与单元测试（已执行）

| 项目 | 结果 | 证据 |
|---|---|---|
| 主 EA 编译 | **通过**：`0 errors, 0 warnings`，1064 ms，生成 `dist/SMC_Trend_EA.ex5`（112,008 bytes） | `dist/compile.log`（默认参数调整后重新编译） |
| SuperTrend/信号参考测试 | **通过**：13 passed, 0 failed, 13 total | `tests/test_signal_reference.py` |
| SMC 参考测试 | **通过**：Ran 54 tests, OK | `tests/test_smc_reference.py` |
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

### 4.2 未完成的验证（必须如实告知）

- [ ] v1.0.0 新默认（C_flip_fixed150）的 USDJPY M1 2026.09—2026.12 回测
- [ ] USDJPY M5 回测
- [ ] 真实 tick / 真实点差 / 佣金 / 隔夜利息成本下的回测（本次仅 Model 1 OHLC）
- [ ] 更长样本与样本外（walk-forward）验证
- [ ] HTF 过滤、SMC BASIC/STRICT、点差过滤、EMA 反向平仓、日亏损强平、固定手数模式等开关的专项测试
- [ ] 模拟盘/实盘前向观察
- [ ] 调参与稳健性检验（不应在未通过样本外前宣称任何收益）

---

## 5. 复现提示

- 编译：`powershell -NoProfile -ExecutionPolicy Bypass -File tools/compile.ps1 -MaxAttempts 40`
- 单元测试：`python tests/test_signal_reference.py`、`python tests/test_smc_reference.py`
- 沙盒回测：`powershell -NoProfile -ExecutionPolicy Bypass -File tools/run_tester.ps1 -Symbol USDJPY -Period M1 -FromDate 2026.09.01 -ToDate 2026.12.20 -Model 1 -Deposit 1000 -Currency USD -Leverage 1000 -SandboxDir <工作区>/tmp/mq5build/tester_sandbox_jpy -ResultDir <工作区>/tmp/mq5build/runs/<name>`；加载预设可用 `-SetFile <*.set>`（经 `ExpertParameters=smc_run.set`，该路径尚未在成功回测中验证）。
- 沙盒只用于策略测试，不向经纪商发送实盘/模拟订单；运行前必须关闭所有真实 `terminal64.exe`。

*本文档不构成投资建议。回测结果（无论盈亏）不代表未来表现；外汇与差价合约交易可能导致本金全部损失。*
