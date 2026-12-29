# Phase 2.5 SuperTrend 消融实验 — 预注册设计

- 版本：P2.5 v1.0（2026-12-29，**任何消融回测运行之前**冻结并单独提交）
- 策略基线：EA v1.11（commit `aef4fcd`；`src/` 中所有默认交易行为必须保持不变）
- 状态：**诊断性研究**，不修改正式 EA 的默认参数/风控，不构成实盘建议。
- 研究问题：v1.11 的负期望是否主要由 SuperTrend（ST）造成？具体拆成：
  1. ST 的**反转出场**是否在破坏收益（A vs B、F vs E）？
  2. 用 ST 翻转作**入场触发**是否优于 EMA 交叉触发（B vs C）？
  3. ST 只作为**方向过滤器**时，对 EMA 交叉策略是否有增益（D vs C）？
  4. EMA 趋势过滤器对 ST 翻转入场是否有增益（A vs F、B vs E）？

## 1. 六个实验臂（全部固定，不做事后增删）

所有臂共用 v1.11 的以下设置：USDJPY M1；初始入金 1,000 USD；杠杆 1:1000；SuperTrend(ATR 10, multiplier 3.0, HL2)；EMA 20/50；HTF 过滤关闭；SMC 过滤关闭；点差过滤开启（max 20 points）；买入/卖出均允许；固定 SL 150 points；TP 2.0R（距离开仓价 300 points）；risk = 权益百分比 0.5%；ExpectancySizer 开启（min samples 15，probe 0.10%，E<=0 时降为 probe）；单品种最多 3 仓；总手数不限；日亏上限 15%（不强制平仓）；允许对冲账户多仓；初始 SL 由经纪商挂单执行。

| ID | 名称（`.set`/run 前缀） | 入场触发 | EMA 20/50 趋势过滤 | ST 反转出场 | 说明 |
|---|---|---|---|---|---|
| A | `A_baseline` | ST 翻转（`flipUp/flipDown`） | 需要（`emaBullish/emaBearish`，含双斜率条件） | **开启** | 与 v1.11 默认行为完全相同 |
| B | `B_st_no_st_exit` | ST 翻转 | 需要（同 A） | **关闭** | 只保留初始 SL/TP，不因 ST 反向而平仓 |
| C | `C_ema_cross_only` | **EMA20/50 交叉**（见 §2） | 不使用斜率/趋势状态作额外过滤 | 不适用（ST 不参与入场/出场） | 纯 EMA 交叉基准；ST 仅作为诊断日志计算，不进入任何决策 |
| D | `D_ema_cross_st_filter` | EMA20/50 交叉 | 不使用斜率/趋势状态过滤；**改用 ST 方向过滤**（多头需 ST=bull，空头需 ST=bear） | 不适用（ST 只作过滤） | 检验 ST 作为方向过滤器的价值；离场仅 SL/TP |
| E | `E_st_no_ema_no_st_exit` | ST 翻转 | **关闭**（忽略 EMA 趋势过滤） | **关闭** | 检验去掉 EMA 过滤后的纯 ST 翻转 + SL/TP |
| F | `F_st_no_ema_st_exit` | ST 翻转 | **关闭**（忽略 EMA 趋势过滤） | **开启** | 补全 2×2（EMA 过滤 × ST 出场），用于交互作用描述 |

- 所有臂的 `InpEntryMode` 固定为 `ENTRY_FLIP_ONLY`；C/D 中它以 EMA 交叉语义解释（`InpEntryMode` 不再影响 C/D）。
- 所有臂的 `InpExitOnEmaCross=false`。A/F 的 ST 反转出场只平掉 EA 自己 magic 的反向持仓；B/C/D/E 无 ST 反转出场。初始 SL/TP 由经纪商处理，所有臂一致。
- C/D 的 EMA 交叉定义（只用已收盘 bar，使用与 EA 相同的 EMA20/50 序列）：
  - 向上交叉：上一根已收盘 bar `fastPrev <= slowPrev`，当前已收盘 bar `fastNow > slowNow`；
  - 向下交叉：上一根已收盘 bar `fastPrev >= slowPrev`，当前已收盘 bar `fastNow < slowNow`；
  - 不额外要求双斜率；首根观测不触发（与 v1.11 相同）。D 另要求 ST 当前方向与交易方向一致。
- 注意：C 不读取 ST 做任何交易决策；但代码仍会计算 ST 以保持日志、指标预热一致。D 的 ST 方向取自当前已收盘 bar 的 `st.dir`。

## 2. 样本设计（运行前已知的数据事实）

- 数据源：`D:\DeepSeek_works\tmp\mq5build\tester_sandbox_exp\Bases\ICMarketsSC-Demo\history\USDJPY\` 下的 `2021.hcc`–`2026.hcc`（只读 QC，未运行任何消融回测）。
- 数据覆盖（从 `.hcc` 直接读取）：
  - 2021：2021-05-05 至 2021-12-31，247,477 根 M1 bar（该年没有 1–4 月数据，实际测试起点以 MT5 可见数据为准）；
  - 2022：371,723 根；2023：371,983 根；2024：373,534 根；2025：372,494 根；2026：368,577 根（到 2026-12-29 13:17 UTC）。
- **六个年度独立回测**（每个年度从新注入的 1,000 USD 开始，避免连续复利净值路径与爆仓截断；与 P2A 相同口径）：
  - 2021.01.01–2021.12.31（实际从 2021-05-05 开始），2022.01.01–2022.12.31，2023.01.01–2023.12.31，2024.01.01–2024.12.31，2025.01.01–2025.12.31，2026.01.01–2026.12.31（数据实际到 2026-12-29）。
- **时间角色**：
  - 2021–2022 为本实验的**外部/后验留出期**：在本预注册提交之前，从未运行或查看过这两年任何 EA 结果；仅用于对冻结后的六臂做一次检验。2021 只有 8 个月，因此称为“部分年度样本”。
  - 2023–2026 为**既有研究期/复制期**：P0/P1/P2A 已看过 v1.11 基线在这些年份的结果；只用于复制、稳定性与内部一致性检查（A 臂必须与 P2A 年度基线对齐，否则视为实现错误并停止）。
- 全部回测：MT5 Strategy Tester Model=1（1-minute OHLC），USDJPY M1，Deposit=1,000 USD，Currency=USD，Leverage=1:1000，经纪商 IC Markets demo 历史；不加载其它 EA。每个 run 使用干净沙盒日志（避免 P2A 那种同日累计日志歧义）。
- 回测脚本只安装新编译的 v1.12 研究版 EA；每轮 `.set` 明确写出全部关键 inputs 与研究臂编号。

## 3. 结果变量与统计

- 解析：每个年度 run 的 MT5 `smc_tester_report.htm` + EA `[TRADE][OPEN]` 日志，逐笔按 `in`/`out` 配对，校验 ticket、方向、手数、开/平仓时间。`risk_usd` = 开仓日志的初始止损风险 `risk=`（与 P2A 同定义）。
- 每笔：
  - `actual_net_usd = profit(out) + commission(in) + commission(out) + swap(out)`；
  - **主结果** `net_R = actual_net_usd / risk_usd`；
  - 次要：`gross_R = profit(out) / risk_usd`；`explicit_cost_R = -(commission(in)+commission(out)+swap(out)) / risk_usd`；`spread_cost_R`（仅描述，见下）；`exit_type` 取 out 行 comment：`tp` 前缀→`TP`，`sl` 前缀→`SL`，其余→`OTHER`（包括 EA 主动平仓；P2A 将 OTHER 标为 ST_REVERSE，本实验按真实语义改名为 OTHER）；持仓分钟数；手数。
  - `spread_cost_usd = spread_pts × 0.001 × 100,000 × lots / entry_price`，只作成本解释，不再从 `net_R` 二次扣除（成交价已含测试器点差）。
- 年度汇总：n、`mean(net_R)`、`median(net_R)`、`total_net_usd`、胜率、PF（`sum(win_usd)/abs(sum(loss_usd))`）、`mean(gross_R)`、`mean(explicit_cost_R)`、`mean(spread_cost_R)`、最大回撤（报告摘要的余额/净值最大回撤，以报告口径记录）、报告总净盈利、报告总交易数、杠杆/质量审计结果。
- 方向与不确定性：按**平仓自然日**做 day-cluster bootstrap（同一天所有交易视为一个 cluster；B=2000，percentile 2.5/97.5，seed=20261229），对 `mean(net_R)` 及预注册对比（Δmean net_R）给出 95% CI。对比采用两臂各自的日 cluster 独立重采样（不配对；即使同日交易也不强行配对），因此是保守区间。
- 固定报告期：
  - **OOS（主检验）**：2021 + 2022 合并所有交易（两个年度 run 的交易合并；年度起始资金各自独立）。同时报告 2021、2022 分年结果。
  - **复制期（次检验）**：2023、2024、2025、2026 分年及合并。
- 预注册对比（全部报告，不因结果改变）：
  1. `B − A`：ST 反转出场效应（负值 = 出场拖累）；
  2. `F − E`：无 EMA 过滤时 ST 反转出场效应（交互检查）；
  3. `B − C`：ST 翻转+EMA 过滤 vs 纯 EMA 交叉（均无 ST 出场、均仅 SL/TP）；
  4. `D − C`：ST 方向过滤对 EMA 交叉的增量；
  5. `A − F`：有 ST 出场时 EMA 过滤的增量；
  6. `B − E`：无 ST 出场时 EMA 过滤的增量。
- **“有正期望证据”标签**（仅用于诊断，不直接改 EA）：一个臂同时满足以下全部条件才在报告中标 `OOS_positive_candidate`：
  1. OOS（2021+2022）交易数 n ≥ 100 且覆盖 ≥ 60 个不同平仓日；
  2. OOS 合并 `mean(net_R) > 0` 且 day-cluster bootstrap 95% CI 下界 > 0；
  3. 2021、2022 两个年度各自 `mean(net_R) > 0`（2021 部分年度也要求 >0）；
  4. OOS 合并 `total_net_usd > 0`，且任一 OOS 年度回测的报告最大回撤 < 25%；
  5. 复制期 2023–2026 合并 `mean(net_R) > 0` 且 `total_net_usd > 0`（稳定性补充条件；若复制期不满足，只能称“OOS 偶然正向、不稳健”）。
- 若某臂 OOS n < 100 或交易数不足，仍报告全部结果，但标注 `underpowered`，不作正向证据。
- 无论结果如何，全部六臂、全部年度、全部对比都写入报告；不进行参数扫描、不做象征性回测挑选。任何进一步调参/改默认 EA 的行为都需要新的预注册和独立留出期。

## 4. 实现与质量门（运行前固定）

- 研究开关（仅新增 inputs，默认必须保持 v1.11 基线行为）：
  - `InpAblationMode`：0=A，1=B，2=C，3=D，4=E，5=F；默认 0。
  - `InpQuietBarLog`：研究运行可关闭逐 bar `[SIGNAL]` 日志以控制日志体积；默认 false，不改变任何交易逻辑。
- 新版本号记为 v1.12（仅新增研究输入与日志开关；默认路径行为不变）。编译必须在 MetaEditor 0 errors 0 warnings；运行 A 臂 2023 年后，其报告核心指标与 P2A `p2a_year_2023` 基线完全一致（净盈利、交易数、PF 等在报告精度内）；若不一致，停止实验并修复，结果不入报告。
- 质量门（任一失败即停止并写报告说明）：报告杠杆 = 1:1000（除已知旧 P2A 之外的新运行）、初始入金 1000 USD、模型 M1、数据质量 100%、报告交易数 = 日志 OPEN 记录数、所有 `risk_usd > 0`、ticket/方向/手数匹配、逐笔 `actual_net_usd` 汇总与报告总净盈利相差 ≤ 0.05 USD/年度、无缺失 ticket。
- 运行顺序（结果不用于中途调整设计）：先编译与 A 臂 2023 一致性检查，再按年度 2021→2026、每年度六臂全部跑完；随后统一解析与计算，不查看中间结果做修改。若需重跑某轮，仅因技术/质量门失败（崩溃、日志累积、数据缺失等），在报告中记录原因与次数。
- 脚本与输出（计划路径，写入后随报告提交）：
  - `tools/`：不修改 `run_tester.ps1` 语义；消融运行 wrapper 及 `.set` 模板放在 `research/p2_5_ablation/`；
  - `research/p2_5_ablation/run_ablation.py`：调用测试器（顺序六臂 × 六年）、收集报告、提取每笔交易与汇总、bootstrap、写 `out/` JSON/CSV 与 `out/RUN_LOG.md`；
  - `research/p2_5_ablation/analyze_ablation.py`：只读解析 + 统计（可重跑）；实际执行入口以最终提交为准，报告记录确切命令；
  - `docs/P2_5_ABLATION_REPORT.md`：最终报告（含运行清单、质量审计、全部结果、结论边界、复现命令）。

## 5. 本阶段不做的改动

- 不改变 v1.11 默认值、默认风控、默认止损止损逻辑、仓位数量/总手数限制、点差过滤、SMC/HTF 代码路径。
- 不将某臂的“正 R”直接当作实盘信号，不根据本实验修改默认 `.set`/EA 默认行为；如需产品化须另立预注册并做独立时段与前向验证。
- 不把 2023–2026 的年际不一致掩盖为 OOS；不将 MT5 Model=1 的点差/滑点近似宣传为真实成交。
- 不增加交易品种（只用 USDJPY M1）；不调整 SL/TP/风险参数；不做多参数优化。

---

执行后注记将追加在文末，不修改上述预注册内容。
