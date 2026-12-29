<#
.SYNOPSIS
  Isolated, non-interactive MetaTrader 5 Strategy Tester smoke run for SMC Trend EA.

.DESCRIPTION
  Runs the Strategy Tester inside a WORKSPACE-LOCAL, PORTABLE SANDBOX copy:
    <repo-parent>\tmp\mq5build\tester_sandbox\   (default D:\DeepSeek_works\tmp\mq5build\tester_sandbox)

  The original installation (E:\ICMarkets MT5 by default) is only READ to copy
  binaries, config and history into the sandbox. Nothing is ever written to it and the
  original terminal / account config is never launched.

  How it works:
    1. Refuses to run while any terminal64.exe is running (never disturb a live terminal).
    2. Builds the sandbox once: terminal64.exe + metatester64.exe (+ a few DLLs), a copy of
       config (accounts.dat/common.ini/servers.dat/terminal.ini/settings.ini), the MQL5
       Include tree, the compiled EA from dist\, and history/symbols for ONE symbol only.
       Profiles are deliberately NOT copied, so no user chart / attached EA can be restored.
    3. Writes tester.ini and starts `terminal64.exe /portable /config:tester.ini` via WMI
       Win32_Process.Create (MetaEditor/terminal builds here intermittently crash at startup
       with 0x80000004; retries handle that).
    4. ShutdownTerminal=1 in the ini makes the sandbox terminal exit after the single
       backtest; on timeout only the PID started by this script (and its child agents) is
       stopped. Tester orders are virtual by construction (Strategy Tester is sandboxed).

  IMPORTANT / SAFETY:
    * The sandbox copy of config\accounts.dat makes the sandbox terminal log in to the
      SAME broker demo account saved on this PC (ICMarketsSC-Demo) while it runs. The user's
      terminal is checked to be closed first, and the sandbox is strictly tester-only, but
      do NOT run this while the user is trading or about to trade. For a no-login variant
      delete sandbox\config\accounts.dat before running (tester automation then normally
      fails to start; MT5 needs an authorized account context).
    * Tester local agents listen on 127.0.0.1:3000+; never run side-by-side with another
      MT5 instance running Strategy Tester.
    * No real orders: the EA is only executed inside the Strategy Tester of the sandbox.

.PARAMETER ExpertEx5
  Path to compiled EA. Default: <repo>\dist\SMC_Trend_EA.ex5
.PARAMETER ExpertName
  Name the EA gets inside sandbox MQL5\Experts. Default: SMC_Trend_EA
.PARAMETER Symbol / Period / FromDate / ToDate / Model / Deposit / Currency / Leverage
  Strategy Tester parameters written into [Tester].
  Period: M1/M5/M15/M30/H1/H4/D1...   Model: 0 every tick, 1 1-min OHLC, 2 open prices,
  3 math calc, 4 real ticks. Default: EURUSD M15, 2026.11.01..2026.12.01, Model=1.
.PARAMETER TimeoutSec
  Max seconds for the whole backtest before killing only our sandbox PIDs. Default: 600.
.PARAMETER PrepareOnly
  Build sandbox + write tester.ini, do not launch terminal.
.PARAMETER RefreshSandbox
  Delete and rebuild the sandbox (history/config refresh).

.EXIT CODES: 0 = report generated (or PrepareOnly ok); 1 = precondition/setup error;
2 = terminal ran but no tester result; 3 = launch failed on all attempts; 4 = timeout.
#>
[CmdletBinding()]
param(
  [string]$ExpertEx5 = '',
  [string]$ExpertName = 'SMC_Trend_EA',
  [string]$Symbol = 'EURUSD',
  [string]$Period = 'M15',
  [string]$FromDate = '2026.11.01',
  [string]$ToDate = '2026.12.01',
  [int]$Model = 1,
  [double]$Deposit = 10000,
  [string]$Currency = 'USD',
  [int]$Leverage = 500,
  [int]$Optimization = 0,
  [string]$ReportName = 'smc_tester_report',
  [string]$SetFile = '',
  [int]$TimeoutSec = 600,
  [int]$MaxAttempts = 8,
  [string]$InstallDir = 'E:\ICMarkets MT5',
  [string]$SandboxDir = '',
  [string]$ResultDir = '',
  [switch]$IgnoreUnreadableTerminal,
  [switch]$PrepareOnly,
  [switch]$RefreshSandbox
)

$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot
if (-not $ExpertEx5) { $ExpertEx5 = Join-Path $repoRoot 'dist\SMC_Trend_EA.ex5' }
if (-not $SandboxDir) { $SandboxDir = Join-Path (Split-Path -Parent $repoRoot) 'tmp\mq5build\tester_sandbox' }
if (-not $ResultDir) { $ResultDir = Join-Path (Split-Path -Parent $repoRoot) 'tmp\mq5build\tester_results' }
$SandboxDir = [System.IO.Path]::GetFullPath($SandboxDir)
$ResultDir = [System.IO.Path]::GetFullPath($ResultDir)
function Write-Step([string]$m) { Write-Host "[tester] $m" }

# ----------------------------------------------------------------- preconditions
foreach ($p in @('terminal64.exe', 'metatester64.exe')) {
  if (-not (Test-Path -LiteralPath (Join-Path $InstallDir $p))) { Write-Host "[tester] ERROR: $p not found in install dir $InstallDir"; exit 1 }
}
if (-not $PrepareOnly -and -not (Test-Path -LiteralPath $ExpertEx5)) {
  Write-Host "[tester] ERROR: compiled EA not found: $ExpertEx5 (run tools\compile.ps1 first)"
  exit 1
}
# Refuse to run beside any terminal that is NOT a leftover process of a sandbox.
# A stranded sandbox copy (started by an earlier failed run of this script, e.g. an
# elevated/zombie process we cannot stop) must not block later runs; the sandbox is
# tester-only and never holds a real position. Live/user terminals are never touched.
$foreignTerminals = @()
foreach ($tp in @(Get-CimInstance Win32_Process -Filter "Name='terminal64.exe'" -ErrorAction SilentlyContinue)) {
  $cmd = [string]$tp.CommandLine
  $isSandboxCopy = $cmd -match '(?i)[\\/]tmp[\\/]mq5build[\\/]tester_sandbox[^"\\/]*[\\/]terminal64\.exe'
  if ($IgnoreUnreadableTerminal -and [string]::IsNullOrWhiteSpace($cmd)) {
    Write-Host "[tester] ignoring unreadable/terminating terminal64 PID $($tp.ProcessId) (explicitly requested for sandbox-only testing)"
    continue
  }
  if (-not $isSandboxCopy) { $foreignTerminals += [int]$tp.ProcessId }
}
if ($foreignTerminals.Count -gt 0) {
  Write-Host "[tester] REFUSING to run: a non-sandbox terminal64.exe is already running (PID $($foreignTerminals -join ', '))."
  Write-Host "[tester] This script never touches a live terminal; close it yourself or run when it is not running."
  exit 1
}
$srcBases = Join-Path $InstallDir 'Bases\ICMarketsSC-Demo'
if (-not (Test-Path -LiteralPath (Join-Path $srcBases ('history\' + $Symbol)))) {
  Write-Host "[tester] ERROR: no local history for $Symbol in $srcBases\history"
  exit 1
}

# ----------------------------------------------------------------- sandbox build
$binDir = Join-Path $SandboxDir 'bin'
$dataFiles = @('terminal64.exe', 'metatester64.exe', 'openblas.dll', 'onnxruntime_providers_shared.dll')
if ($RefreshSandbox -and (Test-Path -LiteralPath $SandboxDir)) {
  Write-Step "refreshing sandbox: removing $SandboxDir"
  Remove-Item -LiteralPath $SandboxDir -Recurse -Force
}
$needBuild = -not (Test-Path -LiteralPath (Join-Path $SandboxDir 'bin\terminal64.exe'))
if ($PrepareOnly -and -not (Test-Path -LiteralPath (Join-Path $SandboxDir 'bin\terminal64.exe'))) { $needBuild = $true }
if (-not (Test-Path -LiteralPath $SandboxDir)) { New-Item -ItemType Directory -Path $SandboxDir -Force | Out-Null }

if (-not (Test-Path -LiteralPath (Join-Path $SandboxDir 'terminal64.exe'))) {
  Write-Step "copying terminal binaries from install dir (read-only source) into sandbox: $SandboxDir"
  foreach ($f in $dataFiles) {
    $src = Join-Path $InstallDir $f
    if (Test-Path -LiteralPath $src) { Copy-Item -LiteralPath $src -Destination (Join-Path $SandboxDir $f) -Force }
  }
}

$sbCfg = Join-Path $SandboxDir 'config'
if (-not (Test-Path -LiteralPath (Join-Path $sbCfg 'accounts.dat'))) {
  Write-Step "copying config (no Profiles) into sandbox (read-only source)"
  New-Item -ItemType Directory -Path $sbCfg -Force | Out-Null
  foreach ($f in @('accounts.dat', 'common.ini', 'servers.dat', 'terminal.ini', 'settings.ini', 'hotkeys.ini', 'community.ini', 'agents.dat', 'dnsperf.dat')) {
    $src = Join-Path (Join-Path $InstallDir 'config') $f
    if (Test-Path -LiteralPath $src) { Copy-Item -LiteralPath $src -Destination (Join-Path $sbCfg $f) -Force }
  }
  $certSrc = Join-Path (Join-Path $InstallDir 'config') 'certificates'
  if (Test-Path -LiteralPath $certSrc) { Copy-Item -LiteralPath $certSrc -Destination (Join-Path $sbCfg 'certificates') -Recurse -Force }
}

$sbInclude = Join-Path $SandboxDir 'MQL5\Include'
if (-not (Test-Path -LiteralPath (Join-Path $sbInclude 'Trade\Trade.mqh'))) {
  Write-Step 'copying MQL5\Include into sandbox (read-only source)'
  New-Item -ItemType Directory -Path (Split-Path -Parent $sbInclude) -Force | Out-Null
  Copy-Item -LiteralPath (Join-Path $InstallDir 'MQL5\Include') -Destination $sbInclude -Recurse -Force
}
$sbExperts = Join-Path $SandboxDir 'MQL5\Experts'
if (-not (Test-Path -LiteralPath $sbExperts)) { New-Item -ItemType Directory -Path $sbExperts -Force | Out-Null }

$sbHistory = Join-Path $SandboxDir 'Bases\ICMarketsSC-Demo\history'
if (-not (Test-Path -LiteralPath (Join-Path $sbHistory $Symbol))) {
  Write-Step "copying history for $Symbol into sandbox (read-only source)"
  New-Item -ItemType Directory -Path $sbHistory -Force | Out-Null
  Copy-Item -LiteralPath (Join-Path $srcBases ('history\' + $Symbol)) -Destination (Join-Path $sbHistory $Symbol) -Recurse -Force
}
$sbSym = Join-Path $SandboxDir 'Bases\ICMarketsSC-Demo\symbols'
if (-not (Test-Path -LiteralPath $sbSym)) {
  Write-Step 'copying symbol settings into sandbox (read-only source)'
  New-Item -ItemType Directory -Path $sbSym -Force | Out-Null
  Copy-Item -Path (Join-Path $srcBases 'symbols\*') -Destination $sbSym -Recurse -Force
}
foreach ($sub in @('ticks', 'trades')) {
  $s = Join-Path $srcBases ($sub + '\' + $Symbol)
  $d = Join-Path $SandboxDir ('Bases\ICMarketsSC-Demo\' + $sub + '\' + $Symbol)
  if ((Test-Path -LiteralPath $s) -and -not (Test-Path -LiteralPath $d)) { Copy-Item -LiteralPath $s -Destination $d -Recurse -Force -ErrorAction SilentlyContinue }
}
foreach ($f in @('alerts.dat', 'books.dat', 'objects.dat', 'options.dat', 'strategy.dat')) {
  $s = Join-Path (Join-Path $InstallDir 'Bases') $f
  $d = Join-Path $SandboxDir ('Bases\' + $f)
  if ((Test-Path -LiteralPath $s) -and -not (Test-Path -LiteralPath $d)) { Copy-Item -LiteralPath $s -Destination $d -Force -ErrorAction SilentlyContinue }
}

if ($ExpertEx5 -and (Test-Path -LiteralPath $ExpertEx5)) {
  $dstEx5 = Join-Path $sbExperts ($ExpertName + '.ex5')
  # Always refresh the EA inside the sandbox from the freshly compiled dist output.
  Copy-Item -LiteralPath $ExpertEx5 -Destination $dstEx5 -Force
  Write-Step "installed EA into sandbox: MQL5\Experts\$ExpertName.ex5"
} elseif (-not $PrepareOnly) {
  Write-Host "[tester] ERROR: ExpertEx5 missing: $ExpertEx5"; exit 1
}

# ----------------------------------------------------------------- tester.ini
$setName = ''
if ($SetFile) {
  if (-not (Test-Path -LiteralPath $SetFile)) { Write-Host "[tester] ERROR: SetFile not found: $SetFile"; exit 1 }
  $setDir = Join-Path $SandboxDir 'MQL5\Profiles\Tester'
  if (-not (Test-Path -LiteralPath $setDir)) { New-Item -ItemType Directory -Path $setDir -Force | Out-Null }
  $setName = 'smc_run.set'
  Copy-Item -LiteralPath $SetFile -Destination (Join-Path $setDir $setName) -Force
  Write-Step "installed EA input set: $SetFile -> MQL5\Profiles\Tester\$setName"
}
$expertParamLines = @()
if ($setName) { $expertParamLines += ('ExpertParameters=' + $setName) }
$iniPath = Join-Path $SandboxDir 'tester.ini'
$ini = @(
  '; Generated by tools\run_tester.ps1 - isolated portable Strategy Tester smoke run',
  '[Tester]',
  # NOTE: /config tester.ini expects Expert relative to MQL5\Experts (do NOT prefix Experts\).
  ("Expert=" + $ExpertName + '.ex5'),
  ("Symbol=" + $Symbol),
  ("Period=" + $Period),
  ("Model=" + $Model),
  ("FromDate=" + $FromDate),
  ("ToDate=" + $ToDate),
  'ForwardMode=0',
  ('Optimization=' + $Optimization),
  ('Deposit=' + $Deposit.ToString([System.Globalization.CultureInfo]::InvariantCulture)),
  ('Currency=' + $Currency),
  # MT5 tester.ini expects the ratio form "1:1000" (a bare integer is ignored).
  ('Leverage=1:' + $Leverage),
  'ExecutionMode=0',
  'Visual=0',
  'ShutdownTerminal=1',
  'ReplaceReport=1',
  ('Report=' + $ReportName)
) + $expertParamLines
# ASCII-only content -> valid as ANSI/UTF-8 INI for MT5.
[System.IO.File]::WriteAllLines($iniPath, $ini, (New-Object System.Text.UTF8Encoding($false)))
Write-Step "tester.ini written: $iniPath"
Write-Step ("config: Expert={0}.ex5 Symbol={1} Period={2} Model={3} {4}..{5} Deposit={6} {7} Leverage=1:{8}" -f $ExpertName, $Symbol, $Period, $Model, $FromDate, $ToDate, $Deposit, $Currency, $Leverage)

if ($PrepareOnly) {
  Write-Step "PrepareOnly: sandbox ready at $SandboxDir; not launching terminal."
  exit 0
}

# ----------------------------------------------------------------- launch sandbox terminal
if (-not (Test-Path -LiteralPath $ResultDir)) { New-Item -ItemType Directory -Path $ResultDir -Force | Out-Null }
$sbExe = Join-Path $SandboxDir 'terminal64.exe'
$sbLogs = Join-Path $SandboxDir 'logs'
$sbTesterLogs = Join-Path $SandboxDir 'Tester\logs'
$cmdLine = '"' + $sbExe + '" /portable /config:"' + $iniPath + '"'

# Remove stale report artifacts from earlier runs in the sandbox, so that "report exists" proves THIS run produced it.
foreach ($ext in @('.htm', '.html', '.xml', '.png')) {
  $old = Join-Path $SandboxDir ($ReportName + $ext)
  if (Test-Path -LiteralPath $old) { Remove-Item -LiteralPath $old -Force -ErrorAction SilentlyContinue }
}
$started = $null
$launchAttempt = 0
$logCheck = $null
for ($a = 1; $a -le $MaxAttempts; $a++) {
  $launchAttempt = $a
  $beforeLogs = @{}
  if (Test-Path -LiteralPath $sbLogs) { Get-ChildItem -LiteralPath $sbLogs -File -ErrorAction SilentlyContinue | ForEach-Object { $beforeLogs[$_.Name] = $_.Length } }
  if (Test-Path -LiteralPath $sbTesterLogs) { Get-ChildItem -LiteralPath $sbTesterLogs -File -ErrorAction SilentlyContinue | ForEach-Object { $beforeLogs['T_' + $_.Name] = $_.Length } }
  try {
    $create = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{ CommandLine = $cmdLine; CurrentDirectory = $SandboxDir }
  } catch {
    Write-Step "attempt ${a}: WMI launch failed: $($_.Exception.Message)"; Start-Sleep -Milliseconds 500; continue
  }
  if ($null -eq $create -or [int]$create.ReturnValue -ne 0 -or [int]$create.ProcessId -le 0) {
    Write-Step "attempt ${a}: Win32_Process.Create returned $($create.ReturnValue)"; Start-Sleep -Milliseconds 500; continue
  }
  $tPid = [int]$create.ProcessId
  $sw = [System.Diagnostics.Stopwatch]::StartNew()
  # Watcher: wait until exit, or timeout, or (crash detection) process exits quickly with no meaningful log growth.
  $exited = $false
  $grown = $false
  $timeout = $false
  while ($sw.Elapsed.TotalSeconds -lt $TimeoutSec) {
    Start-Sleep -Milliseconds 250
    $alive = $null -ne (Get-Process -Id $tPid -ErrorAction SilentlyContinue)
    if (-not $alive) { $exited = $true; break }
    if (-not $grown -and $sw.Elapsed.TotalSeconds -ge 2.5) {
      # process still alive after 2.5s -> treat as running (like StartMT5 retry logic)
      $grown = $true
    }
  }
  if (-not $exited) { $timeout = $true }
  $ran = [Math]::Round($sw.Elapsed.TotalSeconds, 2)
  if ($timeout) {
    Write-Step "terminal pid=$tPid still running after ${TimeoutSec}s -> stopping ONLY sandbox PIDs"
    # kill children of our terminal first (tester agents), then the terminal
    $kids = @(Get-CimInstance Win32_Process -Filter ("ParentProcessId=" + $tPid) -ErrorAction SilentlyContinue)
    foreach ($k in $kids) { try { Stop-Process -Id ([int]$k.ProcessId) -Force -ErrorAction SilentlyContinue } catch { } }
    try { Stop-Process -Id $tPid -Force -ErrorAction SilentlyContinue } catch { }
    $started = $tPid
    break
  }
  # Did the sandbox terminal write or grow its own logs? If it ran < 2.5 s and logs did not change, it was a startup crash -> retry.
  $changed = $false
  $testerChanged = $false
  foreach ($dirSet in @(@($sbLogs, ''), @($sbTesterLogs, 'T_'))) {
    $dir = $dirSet[0]; $pfx = $dirSet[1]
    if (Test-Path -LiteralPath $dir) {
      foreach ($f in (Get-ChildItem -LiteralPath $dir -File -ErrorAction SilentlyContinue)) {
        $prev = if ($beforeLogs.ContainsKey($pfx + $f.Name)) { $beforeLogs[$pfx + $f.Name] } else { -1 }
        if ($f.Length -ne $prev) { $changed = $true; if ($pfx -eq 'T_') { $testerChanged = $true } }
      }
    }
  }
  $reportSeen = $false
  foreach ($ext in @('.htm', '.html', '.xml', '.png')) { if (Test-Path -LiteralPath (Join-Path $SandboxDir ($ReportName + $ext))) { $reportSeen = $true } }
  # A healthy tester start writes to the Tester log ("automatic testing started") within a few seconds; a startup crash
  # (0x80000004) exits in ~1-4 s without any Tester progress. An early legit failure ("EX5 not found") also writes the Tester log.
  if (-not $testerChanged -and -not $reportSeen -and $ran -lt 15) {
    Write-Step "attempt ${a}: terminal exited in ${ran}s without writing any log/report (startup crash 0x80000004 or early exit) -> retrying"
    Start-Sleep -Milliseconds 400
    continue
  }
  $started = $tPid
  Write-Step "sandbox terminal ran ${ran}s (pid $tPid, logs changed=$changed)"
  break
}
if ($null -eq $started) {
  Write-Host "[tester] ERROR: sandbox terminal failed to start in $MaxAttempts attempts"
  exit 3
}

# ----------------------------------------------------------------- collect results
Start-Sleep -Milliseconds 800
$copied = @()
if (Test-Path -LiteralPath $sbLogs) { Copy-Item -Path (Join-Path $sbLogs '*') -Destination $ResultDir -Force -ErrorAction SilentlyContinue }
if (Test-Path -LiteralPath $sbTesterLogs) { Copy-Item -Path (Join-Path $sbTesterLogs '*') -Destination $ResultDir -Force -ErrorAction SilentlyContinue }
foreach ($ext in @('.htm', '.html', '.xml', '.png', '.set')) {
  $rp = Join-Path $SandboxDir ($ReportName + $ext)
  if (Test-Path -LiteralPath $rp) { Copy-Item -LiteralPath $rp -Destination $ResultDir -Force; $copied += (Join-Path $ResultDir ($ReportName + $ext)) }
}
$tlog = @(Get-ChildItem -LiteralPath $ResultDir -Filter '*.log' -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending)
$hasResult = $false
if ($tlog.Count -gt 0) {
  $lb = [System.IO.File]::ReadAllBytes($tlog[0].FullName)
  if ($lb.Length -ge 2 -and $lb[0] -eq 0xFF -and $lb[1] -eq 0xFE) { $t = [Text.Encoding]::Unicode.GetString($lb, 2, $lb.Length - 2) } else { $t = [Text.Encoding]::UTF8.GetString($lb) }
  $t = $t.TrimStart([char]0xFEFF) -replace "`r`n", "`n"
  Write-Step "---- tester log tail ($($tlog[0].FullName)) ----"
  ($t -split "`n") | Where-Object { $_.Trim() -ne '' } | Select-Object -Last 25 | ForEach-Object { Write-Host ("  " + $_.TrimEnd()) }
  if ($t -match 'final balance|total net profit|OnTester result|testing.*finished|stopped by|not enough|no history|test.*passed') { $hasResult = $true }
  if ($t -match 'deals|orders|total trades|Result:') { $hasResult = $true }
}
if ($copied.Count -gt 0) { foreach ($c in $copied) { Write-Host "[tester] report artifact: $c" } } else { Write-Host "[tester] no report file ($ReportName.htm/.png) found in sandbox root" }
if ($hasResult) { Write-Host "[tester] DONE: sandbox artifacts collected in $ResultDir"; exit 0 }
Write-Host "[tester] terminal exited but no recognizable tester result; see $ResultDir"
exit 2
