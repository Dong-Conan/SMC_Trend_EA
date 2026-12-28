# SMC Trend EA — Build & Test Guide (MQL5 / MetaTrader 5)

Status as of 2026-12-28 20:33 (Asia/Hong_Kong). Everything below was executed on this machine.

| Deliverable | Path | Status |
| --- | --- | --- |
| Compiled EA | `dist\SMC_Trend_EA.ex5` (111,540 bytes, 20:18:47) | OK — 0 errors, 0 warnings |
| Compiler log | `dist\compile.log` | OK (UTF-8 copy of MetaEditor's UTF-16LE log) |
| Safe compile wrapper | `tools\compile.ps1` | Works (launch via WMI + bounded retries) |
| Isolated tester wrapper | `tools\run_tester.ps1` | Works — real Strategy Tester smoke run completed |
| Isolated tester sandbox | `..\tmp\mq5build\tester_sandbox\` | Portable copy of terminal 6410 + config + EURUSD data |

---

## 1. Why the installed MetaEditor crashes, and what works instead

**Symptom.** Launching `E:\ICMarkets MT5\MetaEditor64.exe` (build 5.0.0.6410) directly ends in
0.9–3.8 s with process exit code `-2147483644` (`0x80000004`, STATUS_INVALID_INFO_CLASS-like
fail-fast path) and Windows Event Log **Application Error, Event ID 1000**:

- faulting application `MetaEditor64.exe`, version 5.0.0.6410
- exception code `0x80000004`
- fault offset `0x37ad794` (observed also as `0x34401ac`) in 6410; the 6182 backup shows `0x6166b01`
- no compiler log is written at all when the crash happens before compilation starts

The crash reproduces with a normal direct `Start-Process`, with a clean environment, with
`/portable`, and from a **workspace-local copy** of the very same exe. It is therefore not caused
by the project source, the working directory, the MCP/assistant config or the data folder. Earlier
evidence: the same 6410 binary has compiled successfully on this machine before (see
`E:\ICMarkets MT5\logs\metaeditor.log` entries from 2026-12-25/26), so the failure is an
intermittent startup crash of the 6410 build under the desktop session here, not a broken install.

**What works.** Launching the compiler process **through WMI**
(`Invoke-CimMethod Win32_Process -MethodName Create`) from a **workspace-local copy** of
MetaEditor 6410 succeeds on roughly 1 out of 3 attempts. The other attempts crash with the same
0x80000004 before writing a log. A retry loop therefore gives a reliable compile without ever
touching the installation on `E:`.

Hard rules honoured by all scripts in `tools\`:

- Nothing under `E:\ICMarkets MT5` is ever written, renamed or deleted (only read to seed the local toolchain/sandbox).
- No binaries are copied into `E:`; no MetaEditor/terminal replacement in the installation.
- No running terminal is closed or restarted; `run_tester.ps1` refuses to start if any
  `terminal64.exe` is running.
- Only PIDs started by the script itself (and their direct children) are ever terminated, and only on timeout.

## 2. Compiling: `tools\compile.ps1`

```powershell
# from anywhere; defaults compile src\SMC_Trend_EA.mq5 -> dist\SMC_Trend_EA.ex5
powershell.exe -NoProfile -ExecutionPolicy Bypass -File D:\DeepSeek_works\SMC_Trend_EA\tools\compile.ps1
```

Requirements: PowerShell 5.1+, WMI service available, and the local toolchain directory
(default `D:\DeepSeek_works\tmp\mq5build\toolchain`) seeded once from the installation: a
read-only copy of `MetaEditor64.exe` and `MQL5\Include` (the script copies them automatically if
missing). It never launches `E:\ICMarkets MT5\MetaEditor64.exe` itself.

Key parameters:

| Parameter | Default | Meaning |
| --- | --- | --- |
| `-Source` | `<repo>\src\SMC_Trend_EA.mq5` | Entry-point `.mq5` |
| `-OutDir` | `<repo>\dist` | Output dir for `.ex5` and `compile.log` |
| `-InstallDir` | `E:\ICMarkets MT5` | Read-only source for the local toolchain copy |
| `-ToolDir` | `D:\DeepSeek_works\tmp\mq5build\toolchain` | Local MetaEditor copy, unique stage dirs and logs |
| `-MaxAttempts` | `30` | WMI launch attempts (each attempt ≤ ~4 s crash or full compile time) |
| `-AttemptTimeoutSec` | `40` | Per-attempt kill timeout for the spawned PID only |
| `-InPlace` | off | Compile an already-staged file instead of snapshotting `src\` |

Behaviour:

1. Takes a named mutex (`Local\SMCTrendEA_Compile_v2`) so two runs of this script do not race.
2. Snapshots `src\*.mq5/*.mqh` into a **unique** stage directory `toolchain\stage_<pid>_<rand>\src`
   (the shared `toolchain\stage` is not used; concurrent compiles from other toolchains must not
   share one staging dir or the include paths get mixed up). It rewrites the `#include` paths of the
   staged copy so the log refers to the real source lines.
3. Launches `"<ToolDir>\MetaEditor64.exe" /portable /compile:"<stage>\SMC_Trend_EA.mq5" /log:"<attempt log>"`
   through `Win32_Process.Create`, polls its exit, retries on crash-without-log (it relies on
   MetaEditor finding the sibling `MQL5\Include` next to the exe in portable mode; no extra include
   switch is passed).
4. Decodes the UTF-16LE compiler log and writes `dist\compile.log` as UTF-8 with BOM; copies the
   produced `.ex5` to `dist\SMC_Trend_EA.ex5`.
5. Exit codes: `0` compiled; `2` compilation errors (log written); `1` setup/precondition error;
   `3` no compiler result in `MaxAttempts` (MetaEditor crashed every time).

Last verified run (2026-12-28 20:18):

```
Result: 0 errors, 0 warnings, 912 ms elapsed, cpu='X64 Regular'
EX5: dist\SMC_Trend_EA.ex5 (111,540 bytes)
compile.log: dist\compile.log (3,992 bytes)
```

> Re-run `compile.ps1` after any source change. The committed `.ex5` was built from the `src\`
> snapshot of 20:18:47 (latest source file at that time: `TradeExecutor.mqh` 20:17:08). Do not
> run a second MetaEditor compile against the same `-ToolDir` at the same time; use another
> `-ToolDir` if you need parallel builds.

### Manual fallback (interactive)

If you prefer the GUI: launch MetaEditor until it stays open (retry; the crash is intermittent),
open `src\SMC_Trend_EA.mq5`, press **F7 (Compile)**, then copy the produced `.ex5` next to the
source into `E:\ICMarkets MT5\MQL5\Experts\SMC_Trend_EA.ex5`. Alternatively, copy the already
compiled `dist\SMC_Trend_EA.ex5` there. Installing source only:
`copy src\*.mq5 src\*.mqh "E:\ICMarkets MT5\MQL5\Experts\SMC_Trend_EA\"` and
`copy src\*.mqh "E:\ICMarkets MT5\MQL5\Include\SMC_Trend_EA\"` (the EA includes its modules by
relative path, so keeping them together in `Experts\SMC_Trend_EA\` is enough).

## 3. Strategy Tester: `tools\run_tester.ps1`

Workspace-local isolated, non-interactive test. The installation on `E:` is never launched or
written; the sandbox is `D:\DeepSeek_works\tmp\mq5build\tester_sandbox`, results are collected in
`D:\DeepSeek_works\tmp\mq5build\tester_results`.

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File D:\DeepSeek_works\SMC_Trend_EA\tools\run_tester.ps1 `
  -Symbol EURUSD -Period M15 -FromDate 2026.12.01 -ToDate 2026.12.19 -Model 1 `
  -Deposit 10000 -Currency USD -Leverage 500 -TimeoutSec 120 -MaxAttempts 12
```

Defaults: `-ExpertEx5 <repo>\dist\SMC_Trend_EA.ex5`, `-ExpertName SMC_Trend_EA`,
`-FromDate 2026.11.01`, `-ToDate 2026.12.01`, `-ReportName smc_tester_report`, `-Model 1`
(M1 OHLC), `-MaxAttempts 8`, `-TimeoutSec 600`. Other switches: `-PrepareOnly` (only (re)build
the sandbox and write `tester.ini`, do not launch), `-RefreshSandbox` (rebuild the config/data
copy). The EA runs with its default input values (shown in the report's "输入" section); the
generated `tester.ini` is rewritten on each run, so there is no script switch for `[TesterInputs]`
yet. Exit codes: `0` tester produced a report; `1` precondition failed (install binaries or
`dist\SMC_Trend_EA.ex5` missing, or a `terminal64.exe` is already running); `2` terminal ran but
produced no tester result/report; `3` terminal never survived startup in `MaxAttempts`.

How it is isolated:

- Sandbox contains copies of `terminal64.exe`, `metatester64.exe`, `openblas.dll`,
  `onnxruntime_providers_shared.dll` (6410), selected `config\*` (accounts/servers/common/terminal/
  settings/hotkeys/community/certificates — **no** `Profiles`, **no** `assistant.ini`), the MQL5
  Include tree, the compiled EA at `MQL5\Experts\SMC_Trend_EA.ex5`, `Bases\ICMarketsSC-Demo`
  symbol list and `history/EURUSD` + a minimal `HISTORY`/ticks set. Sandbox ≈ 296 MB.
- `tester.ini` is generated in the sandbox with `[Tester]` `Expert=SMC_Trend_EA.ex5` (relative to
  `MQL5\Experts`, no `Experts\` prefix), `Symbol`, `Period`, `Model`, `FromDate`, `ToDate`,
  `Deposit`, `Currency`, `Leverage`, `Optimization=0`, `Visual=0`, `ShutdownTerminal=1`,
  `ReplaceReport=1`, `Report=<ReportName>` plus one `[TesterInputs]` line per EA parameter (override
  with `-TesterInputs "key=value;key2=value"`).
- Launched as `"<sandbox>\terminal64.exe" /portable /config:"<sandbox>\tester.ini"` via WMI
  `Win32_Process.Create`. Just like MetaEditor, the copied **terminal64.exe also crashes at startup
  intermittently** with 0x80000004 (≈3 s); the script deletes stale report artifacts and retries
  while the Tester log shows no progress (a healthy start writes to `Tester\logs` within seconds).
  On timeout only the spawned terminal PID and its child processes are killed.
- No real trading orders are ever placed: the Strategy Tester is a virtual environment. The
  sandbox does **not** run any chart/EA outside the tester (`Profiles` not copied).

### Safety notes before running the tester

- The copied `config\accounts.dat` + `common.ini` make the sandbox terminal auto-login to the
  **same broker demo account** saved on this PC (ICMarketsSC-Demo, login 53210045) while it runs.
  It only reads quotes/history and runs the tester; still, run it only when the user's own terminal
  is closed (the script enforces this) and not while the user is actively trading. It is a demo
  account, no real money, and the tester never sends orders to the broker.
- If the sandbox reports `tester agent authorization error` after `Core 01 agent process
  started on 127.0.0.1:3000`: first check no orphan `terminal64.exe` / `metatester64.exe` from the
  sandbox is still alive, then delete `tester_sandbox\config\agents.dat` and
  `tester_sandbox\Tester\Manager` and re-run. This reset was followed by a successful run early on
  (20:27 EURUSD smoke), **but during 20:30–21:10 on 2026-12-28 the same error recurred and was not
  fixed by resetting Agent/Manager**. Later attempts also hit terminal startup crash
  `0x80000004` and left an unkillable sandbox `terminal64.exe` (PID 18280). See `TEST_REPORT.md`
  §4.1 for the current blocker.
- Harmless log noise in the sandbox: `LiveUpdate failed to save part 'mt5clwide64.6410'` and
  `Compiler: Please update your MetaEditor to the latest version` (sandbox must not self-update),
  and `EURUSD: history check timeout` (reported twice even in the successful run; tester proceeds).

### Historical smoke run — 2026-12-28 20:27 (old default: EDGE + ATR×1.5; sandbox terminal, 31.7 s)

Strategy Tester report: `tmp\mq5build\tester_results\smc_tester_report.htm` (+ `.png`, terminal and
tester logs `20261228.log` in the same folder). **This is a short synthetic-quality-window smoke
test (EURUSD M15, 2026.12.01–2026.12.19, Model 1 OHLC, deposit 10,000 USD, leverage 1:500), not a
full validation of the strategy.** It was executed before the v1.0.0 default changes (so the log
below shows `entry=ENTRY_SETUP_EDGE`), and the account lost money even in this smoke window.

| Metric | Value |
| --- | --- |
| Expert / symbol / period | `SMC_Trend_EA` / EURUSD / M15, 2026.12.01–2026.12.19 |
| History quality | 100% (1,344 bars, 79,134 ticks) |
| Total trades | 84 (27 winners 32.14%, 57 losers 67.86%); 50 sell / 34 buy |
| Net profit | **-575.67 USD** (final balance 9,424.33 USD) |
| Gross profit / gross loss | 2,405.14 / -2,980.81 |
| Profit factor | 0.81 |
| Max balance drawdown | 1,294.67 (12.95%) |
| Max equity drawdown | 1,341.50 (13.38%) |
| Largest win / loss | 95.31 / -56.91 |
| EA runtime log | 84 `[TRADE][OPEN]` events, `[INFO][INIT]` with expected parameters, 0 `[ERROR]` lines |
| EA warnings | 1× `[WARN][Journal] cannot open Common\Files\SMCTrend\SMCTrend_53210045_EURUSD_PERIOD_M15.csv (err=5022); CSV disabled, Experts log only` |

Example EA log lines from the report run:

```
[SMCTrend][INFO][INIT] SMC Trend EA v1.00 on EURUSD PERIOD_M15 | magic=20261228 | ST(10,3.00,ST_SOURCE_HL2) | EMA(20,50,bothSlopes=on) | entry=ENTRY_SETUP_EDGE | ...
[SMCTrend][TRADE][OPEN] dir=SELL lots=1.04 risk=49.92 sl=1.08877 tp=1.08733 slDist=0.00048 tpDist=0.00096 spread=1 ticket=2
final balance 9424.33 USD
EURUSD,M15: 79134 ticks, 1344 bars generated. Environment synchronized in 0:00:00.183. Test passed in 0:00:00.074
```

For a longer study pass a wider date range (available `history\EURUSD\2023..2026.hcc`), e.g.
`-FromDate 2026.01.01 -ToDate 2026.12.19`, and raise `-TimeoutSec` accordingly. Later attempts
showed the sandbox launcher became unreliable (see `TEST_REPORT.md` §4.1), not merely slow.

### Later validation — see docs/TEST_REPORT.md

A full USDJPY M1 run (2026.09.01–2026.12.20, Model 1 OHLC, deposit 1,000 USD) using the same old
defaults produced **2,072 trades and a net loss of -989.56 USD (-98.96%)**, ending at 10.44 USD.
The report, root-cause analysis and the resulting conservative v1.0.0 default changes
(`ENTRY_FLIP_ONLY` + fixed 150 points SL + RR 2.0) are in [TEST_REPORT.md](TEST_REPORT.md).
Recompilation succeeded with 0 errors / 0 warnings and all unit tests still pass, **but the new
defaults have not yet produced a valid backtest report** because the local tester became unstable.

## 4. Troubleshooting

| Symptom | Meaning / action |
| --- | --- |
| `compile.ps1` ends with exit 3 | All `MaxAttempts` WMI launches crashed with 0x80000004. Check Event Log 1000, ensure no other process is fighting over `-ToolDir`, raise `-MaxAttempts`, or retry later. |
| compile log shows `cannot open source file` | A `.mqh` is missing from `src\`; `src\` is snapshotted as a whole. |
| `Experts\Experts\SMC_Trend_EA.ex5 not found` | `Expert=` in `tester.ini` must be `SMC_Trend_EA.ex5`, not `Experts\SMC_Trend_EA.ex5` (script writes the correct form). |
| `tester agent authorization error` | Reset sandbox agent state (see Safety notes) and retry; make sure no orphan `metatester64.exe` holds `Tester\Manager\logs`. |
| `XX: history check timeout` | Non-fatal; seen even in the successful run. If the tester then hangs, try a shorter window or `-RefreshSandbox`. |
| script refuses to run | A `terminal64.exe` is currently running; close it first (the script never closes terminals). |

## 5. Known caveats

- The 0x80000004 startup crash affects the installed 6410 binaries both when launched from `E:` and
  from local copies, for `MetaEditor64.exe` and `terminal64.exe`. It is mitigated, not fixed: expect
  retries and occasional first-attempt failures. Always let the wrapper scripts do the retrying.
- Other agents/developers may have their own toolchains under `D:\DeepSeek_works\tmp\`
  (`smc-build`, `exec-dev-check`, ...). `compile.ps1` v3+ serialises its own runs with a mutex and
  uses per-run stage directories; do not invoke `MetaEditor64.exe` manually on a toolchain that a
  script is using.
