# 安装、编译与使用指南

本文说明如何在 MetaTrader 5 中安装、编译并挂载 SMC Trend EA，以及预设加载、日志位置与常见问题。

> **状态声明**：v1.0.0 源码已通过 MetaEditor 编译（0 errors / 0 warnings）与 67 项单元/参考测试，但**策略尚未完成回测验证，属实验性预发布版本，不可直接用于真实资金**。已验证内容、旧默认回测的严重亏损与未完成项见 [TEST_REPORT.md](TEST_REPORT.md)。

---

## 1. 前置条件

- Windows 上已安装并可登录的 **MetaTrader 5** 终端（IC Markets 或任意 MT5 券商均可，本文路径以终端数据目录为准）。
- 一个**模拟/演示（Demo）**账户，账户类型为 **Hedging（对冲）**，交易品种包含 **USDJPY**，图表周期可切换 M1 / M5。
- 账户杠杆：**1:1000** 为本项目确认的测试账户条件（EA 本身没有杠杆参数；实际可用杠杆受经纪商上限约束，旧基线报告显示为 1:500，详见 [RISK_NOTES.md](RISK_NOTES.md) 与 [TEST_REPORT.md](TEST_REPORT.md)）。
- 建议先在模拟账户运行；本 EA 不承诺盈利。

---

## 2. 复制源码到终端数据目录

1. 在 MT5 菜单选择 **文件 → 打开数据文件夹（File → Open Data Folder）**，进入 `<数据文件夹>\MQL5\`。
2. 在 `MQL5\Experts\` 下新建文件夹 `SMC_Trend_EA`，得到 `MQL5\Experts\SMC_Trend_EA\`。
3. 将仓库 `src/` 下的**所有文件**（`SMC_Trend_EA.mq5` 及全部 `.mqh` 模块）复制进该目录，**保持在同一目录**——主 EA 使用 `#include "..."` 相对路径引用同目录头文件，缺少任何一个 `.mqh` 都会导致编译失败。

复制完成后的目录应类似：

```
<数据文件夹>\MQL5\Experts\SMC_Trend_EA\
├─ SMC_Trend_EA.mq5      （主 EA）
├─ Types.mqh
├─ Inputs.mqh
├─ SignalEngine.mqh
├─ SuperTrend.mqh
├─ EmaTrend.mqh
├─ SmcFilter.mqh
├─ RiskManager.mqh
├─ DailyLossGuard.mqh
├─ TradeExecutor.mqh
├─ InstanceLock.mqh
└─ Journal.mqh
```

> 若仓库 `src/` 中个别模块文件名与上表略有出入，以 `src/` 实际内容为准；关键是**整目录一起复制**。

---

## 3. 在 MetaEditor 中编译

1. 在 MT5 按 **F4** 打开 **MetaEditor**（或通过"工具 → MetaQuotes Language Editor"）。
2. 在导航器中展开 `Experts\SMC_Trend_EA`，双击打开 `SMC_Trend_EA.mq5`。
3. 按 **F7**（或工具栏 **Compile / 编写**）编译。
4. 查看 MetaEditor 底部"错误（Errors）"窗口：编译成功时输出 `SMC_Trend_EA.ex5`（与 `SMC_Trend_EA.mq5` 同目录），并显示 `0 errors`（若有警告会列出）。
5. 若编译失败，请把完整错误信息反馈给开发/集成人员；不要自行删改模块文件来"绕过"错误。

**编译与测试当前状态**：v1.0.0 已编译通过并生成 `dist/SMC_Trend_EA.ex5`；详细证据与回测验证缺口以 [TEST_REPORT.md](TEST_REPORT.md) 为准。

> 说明：在部分环境中（例如终端正在运行且占用 `.ex5`，或安装目录只读）编译输出可能无法直接写入运行中的终端。构建人员可能改为在仓库 `dist/` 输出或使用独立构建流程；最终生效的 `.ex5` 需位于 `MQL5\Experts\SMC_Trend_EA\` 才能被终端识别。具体以 `docs/BUILD.md` 与 `docs/TEST_REPORT.md` 为准。

---

## 4. 刷新导航器并挂载到图表

1. 回到 MT5。若编译时终端未同步，在"导航器（Navigator）→ 专家顾问（Expert Advisors）"上右键选择 **刷新（Refresh）**；确认列表中出现 `SMC_Trend_EA`。
2. 准备图表：打开 **USDJPY**，周期选择 **M1** 或 **M5**。
3. 从导航器把 `SMC_Trend_EA` 拖到该图表，或右键 →"附加到图表"。
4. 在弹出的属性对话框中：
   - **常用（Common）** 页：勾选 **允许算法交易（Allow Algo Trading）**；
   - **输入（Inputs）** 页：核对核心参数；可直接点 **加载（Load）** 选择 `presets/USDJPY_M1.set` 或 `presets/USDJPY_M5.set`（见第 6 节）；
   - 点击 **确定（OK）**。
5. 确认终端工具栏的 **算法交易（Algo Trading）** 按钮处于开启状态（否则 EA 不会交易，图表右上角图标带禁用标记）。
6. 观察图表右上角 EA 图标与"专家（Experts）"标签页日志：应看到初始化信息（参数、账户、Magic、锁状态、日亏损基线等）。若日志出现 `invalid inputs: ...`，说明参数组合非法，需按提示修正。

---

## 5. 与账户内其他 EA 共处

- 本地演示账户上已经存在其他 EA 在运行（见 [RESEARCH_NOTES.md](RESEARCH_NOTES.md) 第 6 节）。本 EA **只管理 `POSITION_MAGIC == InpMagicNumber` 的持仓**，不会平掉、修改或统计其他 EA/手动订单；这一隔离依赖 Magic 与账户为 Hedging 类型。
- **不要修改其他 EA 的图表或参数**；也不要把本 EA 挂到其他 EA 正在使用的同一图表上（虽然不会互相平仓，但图表资源、EA 切换与 Algo Trading 开关会影响彼此）。
- **若复制一份本 EA 单独运行**（例如另做一个实验参数版本）：必须为该副本设置**不同的 `InpMagicNumber`**，否则两份实例会互相把对方的持仓当作自己的持仓来管理（平仓/计数/总手数统计都会串）。同时，日亏损基线是按账户 login 共享的，同一账户的副本会共用同一基线。
- 在 **Netting（净额）** 账户上，同一品种只有一个净头寸，其他 EA 或手动交易会与本 EA 合并，Magic 隔离不成立；本 EA 的目标账户类型是 **Hedging**，Netting 下功能退化为每品种 1 笔。

---

## 6. 加载预设（presets/）

本仓库提供两个起始预设（当前值与 `src/Inputs.mqh` 的 v1.0.0 默认值一致：`ENTRY_FLIP_ONLY` + 固定 150 points 止损 + RR 2.0；属保守默认、**尚未完成回测验证**，仅供模拟测试起步）：

| 文件 | 适用图表 | 说明 |
|---|---|---|
| `presets/USDJPY_M1.set` | USDJPY M1 | v1.0.0 保守默认（翻转入场、固定 150 points 止损、SMC 关闭、HTF 关闭、风险 0.5%、日亏损 15%、点差 20 points 等） |
| `presets/USDJPY_M5.set` | USDJPY M5 | v1.0.0 保守默认（同上；M5 未单独回测） |

**加载步骤**：

1. 把 `presets/*.set` 复制到任意易找目录（或终端数据目录的 `MQL5\Presets\`）。
2. 在 EA 属性对话框 → **输入（Inputs）** 页，点击右下角 **加载（Load）**，选择对应 `.set` 文件 → 确定。
3. 或在 **策略测试器（Strategy Tester）** 的 EA 参数页同样点 **加载** 选择 `.set`。

**提示**：

- 两个预设当前内容完全相同（仅文件名/首行注释区分 M1/M5）。预设注释明确提醒：请按自己的经纪商核对 `InpMaxSpreadPoints`、风险与交易时段；M1 与 M5 应有各自的回测后再决定是否差异化调参。
- `.set` 文件是纯文本 `参数名=值`；`InpHtfTimeframe=16385` 对应 `PERIOD_H1`。
- 修改参数后再次保存 `.set` 时，MT5 会把所有输入（包括未改动的）写入；建议每次回测使用不同文件名以免覆盖基线。

---

## 7. 日志与监控

- **Experts 日志**：终端"专家（Experts）"标签页实时显示；也可在"工具箱 → 专家"查看历史。所有级别（Info/Warn/Error/Trade）都会输出到这里。
- **CSV 文件日志**（`InpEnableJournal=true` 时）：写入**公共文件目录**（Common Files）下的 `SMCTrend` 文件夹，即：

  ```
  <数据文件夹的上级公共目录>\Files\SMCTrend\
  ```

  在 MT5 中通过 **文件 → 打开数据文件夹 → 公共文件（Common Files）→ Files → SMCTrend** 定位（典型路径为 `C:\Users\<用户名>\AppData\Roaming\MetaQuotes\Terminal\Common\Files\SMCTrend`）。
- CSV 每行格式为 `server_time;level;module;message`（消息内的分号/换行会替换为空格）；具体文件名以实现为准（通常包含账户/品种/周期信息）。
- 若 CSV 文件不可写，EA 只打印一次警告并继续运行，不影响交易逻辑，但会丢失文件审计记录。
- 开启 `InpVerboseLog=true` 可在排错时输出更详细的每根 K 线诊断信息。

---

## 8. 回测与优化注意事项

- **策略测试器**中单实例锁自动禁用（视为锁主），不会因锁影响回测/优化。
- 回测请使用 **Hedging** 类型的测试账户设置，并尽量选"每笔 tick"或真实 tick 数据，计入真实点差/佣金/隔夜利息；用默认点差回测会低估成本。
- 首版默认图表为 USDJPY M1/M5；参数不针对单一品种硬编码，其他品种/周期需自行回测。
- 日亏损基线与锁依赖终端的 `GlobalVariables`；回测中不共享实盘终端的全局变量（测试器环境隔离）。

---

## 9. 卸载与清理

1. 在图表上选中 EA → 右键"专家顾问 → 移除"（或关闭图表）；`OnDeinit` 会在锁仍属于自己时删除锁的全局变量（锁名含账户 login 与品种）。
2. 如需彻底移除：从 `MQL5\Experts\SMC_Trend_EA\` 删除源码与 `.ex5`，在导航器中刷新。
3. 日亏损基线全局变量 `SMCT_<login>_DAY`、`SMCT_<login>_DAYEQ` 会保留：**不要在同一天内随意删除**，否则会以删除后首次运行时的权益重新建立基线（相当于重置当日熔断状态）。如需查看，可在 MT5"工具 → 全局变量（Global Variables）"中检索 `SMCT_`。
4. 本 EA 不读写 SMC Analytics 指标的对象，卸载/重装不会影响该指标。

---

## 10. 常见问题排查

| 现象 | 可能原因与处理 |
|---|---|
| 编译报"cannot open source file ..." | `src/` 下文件未整目录复制到 `MQL5\Experts\SMC_Trend_EA\`，或混入了子目录；确保所有 `.mqh` 与主 `.mq5` 同目录 |
| 导航器看不到 EA | 未刷新导航器，或 `.ex5` 未生成在 `MQL5\Experts\SMC_Trend_EA\`；确认编译输出 |
| 挂上图表后日志提示 `invalid inputs: ...` | 参数组合不合法（如 HTF 周期 ≤ 图表周期、快慢 EMA 周期相同、RR ≤ 0、日亏损限制启用但不在 (0,100] 等）；按日志修正或加载预设 |
| 挂上后长时间不交易 | 正常情况：启动后第一个新收盘 K 线只记录状态不交易；还需满足 SuperTrend 方向 + EMA 趋势 + 过滤器、点差 ≤ 阈值、不在日亏损阻断/冷却期、未达到持仓上限、非只读观察者；请查看日志原因 |
| 日志显示观察者（observer）/未能取得锁 | 同一账户同一品种已有另一张图表的本 EA 在交易；关闭多余图表，或等待 `InpLockTimeoutSeconds` 秒锁过期后由存活实例接管 |
| 没有开仓但有点差告警 | 点差超过 `InpMaxSpreadPoints` 只跳过新开仓，属预期保护；可按经纪商常规点差与回测决定是否调大或关闭 |
| 触发日亏损后不再开仓 | 设计如此：blocked 持续到服务器日期变化或全局变量被清除/新的一天重启；默认不强平已有持仓（由 SL/TP 与反向信号管理） |
| Algo Trading 按钮关闭/EA 图标带禁用标记 | 打开工具栏"算法交易"；确认 EA 属性中勾选了"允许算法交易" |
| CSV 日志没有生成 | 公共文件目录 `Common\Files\SMCTrend` 不可写，或 `InpEnableJournal=false`；查看 Experts 日志中的一次性警告 |
| 回测无交易 | 确认测试区间足够（至少 100 根以上已收盘 K 线，启用 SMC 需更多）、周期为 M1/M5、参数已加载、账户类型设置正确 |

---

## 11. 安全提醒

- 先模拟盘运行，确认信号、日志、持仓上限、日亏损阻断均符合预期，再用真实成本回测，最后才考虑小资金实盘。
- 不要与他人共享的账户上随意修改 `InpMagicNumber`；修改后 EA 不再管理旧 Magic 的持仓。
- 实盘前阅读 [RISK_NOTES.md](RISK_NOTES.md) 与 README 的"设计假设"和"风险声明"。
