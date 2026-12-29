# Phase 2A Trade Attribution — 预注册分析设计

- 版本：P2A v1.0（2026-12-29，分析脚本首次运行前冻结）
- 策略版本：EA v1.11（commit `ec3657b`，即 P1 结束后的版本）
- 状态：**只读归因研究。不修改 EA 交易逻辑、预算、参数或默认风控；不构成实盘建议。**
- 目标：在统一回测口径下，回答交易结果如何按方向、时段、波动/趋势状态、趋势结构特征和成本拆解分布，并列出经得起时间稳定性检查的候选正期望子群（如有）。本阶段只做发现，不做参数优化或上线。

## 1. 样本与数据

### 1.1 主样本：四个“每年新注入 1,000 USD”的年度回测

连续复利长跑会在净值归零后停止交易，把权益路径效应混入单笔期望。为使每年样本有相同的起始资金，主样本由四个独立年度回测拼接而成：

| run | 区间（MT5 服务器时间） | 备注 |
|---|---|---|
| `p2a_year_2023` | 2023.01.03 – 2023.12.29 | 2023-01-02 用于指标预热 |
| `p2a_year_2024` | 2024.01.02 – 2024.12.31 | 年初从新 1,000 USD 开始 |
| `p2a_year_2025` | 2025.01.02 – 2025.12.31 | 同上 |
| `p2a_year_2026` | 2026.01.02 – 2026.12.26 | 截至最新完整周；行情文件实际到 2026-12-29 |

共同口径：

- 品种/周期：USDJPY，M1；模型：MT5 “1 minute OHLC”（Model=1），数据质量应为 100%。
- 初始入金：1,000 USD；币种：USD；杠杆：**1:1000**。`tools/run_tester.ps1` 已修正为向 `tester.ini` 写入 `Leverage=1:1000`；每轮回测日志的 `INIT Account=` 行和报告必须显示 1:1000，否则该轮不进入主样本。
- EA：`dist/SMC_Trend_EA.ex5`（v1.11），不加载任何 SetFile，使用编译默认参数（`ENTRY_FLIP_ONLY`、EMA 20/50、SuperTrend ATR 10 / 3.0 / HL2、HTF off、SMC off、固定 150 点 SL / 2R TP、ExpectancySizer on、base risk 0.5%、probe 0.10%、日亏上限 15%）。
- 样本量参考：连续复利长跑（`p2a_extended_lev1000`，2023.03.01–2026.12.26，1:1000）产生 10,225 笔后于 2026-01-14 因余额过低停止，总和净亏 -997.72 USD。连续长跑只作权益路径敏感性的对照，**不与年度主样本合并**（避免重复计数）。
- 年度回测日志是同一沙盒当日累积日志，解析时必须从最后一处 `[INFO][INIT]` 开始，不能直接统计整份日志。

### 1.2 单笔交易与结果变量

- 分析单位：每笔已平仓交易（round turn）。从 MT5 报告成交表按 `in` / `out` 行严格配对；用报告 `time`、`type`、`lots`、`price`、`commission`、`swap`、`profit`、`comment` 与 EA 日志 `[TRADE][OPEN] ... ticket=...` 交叉核对方向、开仓时间、手数；缺失或不一致即报错停止，不静默丢弃。
- `risk_usd`：取 EA 开仓日志的初始止损风险（`risk=`），不是事后最大亏损。
- `actual_net_usd = profit(out) + commission(in) + commission(out) + swap(out)`；汇总必须与报告“总净盈利”一致（容差 0.05 USD/整轮）。
- **主要结果**：`net_R = actual_net_usd / risk_usd`，单笔完整成本后的 R 倍数。
- 次要结果：
  - `gross_R = profit(out) / risk_usd`（经纪商价格口径毛盈亏，已含测试器买卖价差造成的成交差异，未扣佣金/库存费）；
  - `explicit_cost_R = -(commission_in + commission_out + swap_out) / risk_usd`（正数=成本拖累）；
  - `spread_cost_R`（见 1.3 的价差成本估算，正数=成本拖累）；
  - `net_usd = actual_net_usd`，`lots`，`hold_minutes`，`exit_type`。
- **表现汇总**：n、净 R 均值与中位数、按平仓日聚类的 bootstrap 95% CI（见 1.4）、总净 USD、胜率（net_usd>0）、PF（`sum(净盈利)/|sum(净亏损)|`，按 USD）、平均 `gross_R`、平均 `explicit_cost_R`、平均 `spread_cost_R`、成本占毛盈利比（`sum(total_cost_usd) / sum(盈利交易的 gross_usd_positive)`，分母为正）。

### 1.3 成本拆解

- 显式成本：佣金 + 库存费（均为报告成交字段，不计入点差，避免重复）。
- 价差成本估算（仅 USDJPY）：`spread_cost_usd = spread_pts × 0.001 × contract × lots / entry_price`，其中 `spread_pts` 取 EA 开仓日志该笔记录的 `spread=`，`contract = 100000`，`entry_price` 为开仓价（JPY per USD）。这是开仓时点的单次往返点差估计，不含滑点/新闻跳空；Model=1 的历史报价只适合近似，不能与 tick 级实测混淆。
- 总成本估计 `total_cost_usd = -(comm_in+comm_out+swap) + spread_cost_usd`（正数=拖累）；`total_cost_R = total_cost_usd / risk_usd`。
- 注意：`gross_usd` 的成交价已部分反映点差，`net_R` 不再二次扣减 `spread_cost_R`；价差成本仅用于解释成本结构。
- 成本占比同时报告：整体 `total_cost_usd / sum(gross_usd_positive)`、`explicit_cost_usd / sum(gross_usd_positive)`、`spread_cost_usd / sum(gross_usd_positive)`。分母只用盈利交易的毛盈利合计，避免亏损交易导致分母为负或失真。

### 1.4 统计与稳定性规则

- **方向与不确定性**：净 R 均值按平仓自然日做 day-cluster bootstrap（同一天多笔交易视为相关），B=2000，percentile 2.5/97.5，随机种子 20261229。没有显著 p 值宣称；分组结果全部报告，不只挑好组。
- **年度稳定性**：每个分组同时报告 2023/2024/2025/2026 各年的 n 与净 R 均值。2026 截至 12 月 26 日（回测若因资金不足提前停手按实际 n 报告）。由于 2026 年含此前 P0/P1 已观察过的时间窗，2026 只作近期稳健性参考，不称 untouched OOS。
- **候选正期望子群**（探索性标签，非上线门槛）同时满足以下四条才标记 `candidate_positive=True`：
  1. 合并样本 n≥300 且至少 100 个不同的平仓日；
  2. 合并样本 `mean(net_R) > 0`，且按日 bootstrap 的 95% CI 下界 > 0；
  3. 2023、2024、2025 三个完整年度中，每个年度该子群 n≥30 且 `mean(net_R) > 0`；
  4. 2026 年（n≥30 时）`mean(net_R) > 0`（2026 n<30 时标记为不满足，保持保守）。
- 满足候选条件也不等于可交易：必须经过独立时间段的预注册前瞻/留出验证和成本敏感性检查后才能考虑进入 Phase 2B。
- 多重比较：固定分组数量约 10 个维度及其部分两两交叉，未做正式多重检验校正；在 10k 级样本里出现个别“看起来正”的切片很可能是选择偏差。报告将明确列出全部检验数，并把候选结论视为待验证假设。

## 2. 特征定义

所有“事前”特征只使用**开仓分钟之前最后一根已收盘 M1 K 线**及更早的历史计算，使用 `in_time` 向下取整到分钟，绝不使用开仓后任何 bar。`in_time` 来自报告 `in` 行（MT5 服务器时间）。

### 2.1 事前可用特征（可作为未来规则候选）

| 特征 | 定义 | 分组 |
|---|---|---|
| 方向 `dir` | 报告开仓类型：BUY/SELL。v1.11 默认多空都开。 | BUY / SELL |
| 入场时段 `session` | 开仓时间（服务器时间）的小时 | Asia 00–06 / London 07–12 / New York 13–20 / Rollover 21–23 |
| 星期 `dow` | 开仓日星期 | Mon–Fri |
| ADX 趋势强度 `adx_regime` | Wilder ADX(14)，用 M1 高/低/收计算，取最后一根已收盘 bar | Range <20 / Transition 20–<25 / Trend ≥25 |
| ATR 波动状态 `atr_regime` | `atr14`（Wilder ATR(14)）；`atr_rel = atr14 / SMA(atr14, 240)`，均在最后已收盘 bar | Low <0.8 / Normal 0.8–1.2 / High >1.2 |
| EMA 发散度 `ema_sep_bucket` | `abs(EMA20 - EMA50) / atr14`（最后已收盘 bar） | Weak <0.5 / Medium 0.5–<1.0 / Strong ≥1.0 |
| 翻转前 SuperTrend 趋势时长 `prior_trend_bucket` | 最后一根已收盘 bar 若为 ST 翻转：翻转前一段反向 ST 趋势持续的 M1 bar 数（`trend_age_prev`） | Short ≤15 / Medium 16–60 / Long >60 |
| HTF 趋势一致性 `htf_align` | M1 重采样为 H1；H1 EMA50/EMA200 方向：up=EMA50>EMA200 且 EMA50、EMA200 均高于 3 根 H1 前；down 对称；否则 neutral。取开仓前最后一根已收盘 H1 bar。 | Aligned（与开仓方向一致）/ Opposed / Neutral |
| 年份 `year` | 所属年度回测（新注入 1,000 USD 的轮次） | 2023 / 2024 / 2025 / 2026 |
| 手数 `lots` | 报告开仓手数（受风控与最小手数影响，仅描述，不是可选信号） | 描述统计，不用于候选分组门槛 |

- SuperTrend 方向与翻转用与 EA `src/SuperTrend.mqh` 相同的规则重算（Wilder ATR(10)、HL2、乘数 3.0、上/下轨与翻转条件）。若重算的“最后一根已收盘 bar 位于新方向且恰好翻转”与日志/开仓方向不一致，记录 `feature_check_ok` 和 `st_recomputed_vs_log` 字段供质量审计，不静默改样本。
- 所有 EMA/ATR/ADX 在全部 2023–2026 连续 M1 历史上重算（预热数据从 2023-01-02 起）；指标递推跨年连续，不回填未来数据。因年度回测在年初的 1,000 USD 重置只改变仓位与净值，不改变价格指标。

### 2.2 仅用于描述、不可用于未来过滤的特征（事后/路径变量）

| 特征 | 定义 | 分组 |
|---|---|---|
| 平仓类型 `exit_type` | 报告 out 行 comment：`tp `→TP；`sl `→SL；其他→ST_REVERSE | TP / SL / ST_REVERSE |
| 持仓时长 `hold_bucket` | 报告 out_time − in_time（分钟） | <5 / 5–15 / 15–60 / 60–240 / >240 min |

这两类只用于解释“钱在何处实现/亏损”，明确标注为事后归因，不进入候选正期望过滤器的条件。

### 2.3 固定分组清单（全部报告，不因结果删改）

1. overall
2. year
3. dir
4. session
5. hour（24 行，探索性描述）
6. dow
7. adx_regime
8. atr_regime
9. ema_sep_bucket
10. prior_trend_bucket
11. htf_align
12. exit_type（描述）
13. hold_bucket（描述）
14. 两两交叉（仅探索，不参与 `candidate_positive` 判定，因每组样本更小且多重比较更多）：dir×adx_regime、dir×session、dir×atr_regime、dir×htf_align、adx_regime×atr_regime、dir×prior_trend_bucket。

## 3. 统计输出与复现

- 脚本：`research/p2a_attribution/run_p2a_attribution.py`（只读报告/日志/HCC，不改 EA）。
- 输出：`research/p2a_attribution/out/trades_attribution.csv`、`attribution_summary.csv`、`attribution_summary.json`；以及连续复利对照运行的质量摘要。
- 数据质量审计必须通过：每年报告交易数=日志 OPEN 数、无缺失 ticket、无方向不一致、报告总净盈利与逐笔汇总一致（±0.05 USD/整轮）、杠杆和模型正确、数据质量 100%。否则停止并报告，不解读结果。
- 脚本参数与依赖：`py -3.13`；`pandas`、`numpy`；读取 `.hcc` 需要工作区 `tmp/hcc-reader`（不随仓库提交）；运行命令见报告末尾。

## 4. 本阶段明确不做的事

- 不修改 EA 参数/逻辑/默认风控，不做参数优化或基因优化。
- 不把归因结果直接用于实盘，不把探索性子群当作已验证策略。
- 不将 MT5 Model=1 的价差成本估算冒充逐笔/tick 实测；不把 15 个品种当作独立重复样本扩大显著性（本轮先只做 USDJPY M1）。
- 不在未通过独立留出验证前进入 Phase 2B 编码或测试候选过滤器。

---

## 执行后注记（2026-12-29 19:25 +08，未改动上述设计）

- 本文件在回测前起草，但**未在运行前单独 Git commit 锁定**。文件最后写入时间为 19:16:54，晚于首年（2023）报告生成时间 19:16:26，早于其余年度回测与最终汇总输出（19:19–19:20）。因此本轮严格意义上是**探索性归因**，不是确证性预注册检验；见 [P2A 归因报告 §1.4](P2A_ATTRIBUTION_REPORT.md#14-事前事后特征与多重比较边界)。
- 实现与设计唯一的口径修正：`explicit_cost_usd` 不把库存费正收益（credit）截断为 0，而按 `-(comm_in + comm_out + swap)` 保留负成本（正收益）；修正前后 `actual_net_usd`/报告总净盈亏逐年完全一致，只有显式成本均值由 0.0812R 更正为 0.0806R。其余分组阈值、bootstrap 参数与候选门槛未因结果改动。
- 结果：四年独立年度回测共 14,382 笔，全部年度亏损；`candidate_positive_groups = []`。详见 [docs/P2A_ATTRIBUTION_REPORT.md](P2A_ATTRIBUTION_REPORT.md)。
