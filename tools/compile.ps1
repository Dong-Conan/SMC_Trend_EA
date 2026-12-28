<#
.SYNOPSIS
  Safe, non-invasive MQL5 build for SMC Trend EA (MetaTrader 5 / MetaEditor 5.0.0.6410).

.DESCRIPTION
  Compiles src\SMC_Trend_EA.mq5 to dist\SMC_Trend_EA.ex5 and writes dist\compile.log.

  Why this script exists:
    * MetaEditor64.exe launched directly from the DSH/agent shell tree crashes during
      startup with an unhandled single-step exception (0x80000004, exit -2147483644).
      Even via WMI the startup crash is intermittent (observed roughly 1 success in
      1-3 launches, the same behaviour the user's StartMT5.ps1 retries for terminal64).
      Retrying is therefore required.
    * Launching MetaEditor through WMI Win32_Process.Create, from a workspace-local
      copy of the toolchain, works without touching E:\ICMarkets MT5 at all.
    * MetaEditor also crashes with 0x80000004 if /compile points to a missing file,
      so the script stages a complete snapshot and checks it exists before launching.

  Safety properties:
    * NEVER writes to the MT5 installation (E:\ICMarkets MT5 by default). The exe and
      MQL5\Include are only READ (copied into a workspace-local toolchain cache).
    * Only the MetaEditor process created by this script (by PID) is ever stopped.
    * Never touches terminal64.exe / running terminal / user configuration.

.PARAMETER Source
  .mq5 file to compile. Default: <repo>\src\SMC_Trend_EA.mq5

.PARAMETER OutDir
  Output directory for <name>.ex5 and compile.log. Default: <repo>\dist

.PARAMETER InstallDir
  MT5 installation to copy MetaEditor64.exe / MQL5\Include from (read-only).
  Default: E:\ICMarkets MT5

.PARAMETER ToolDir
  Workspace-local toolchain cache. Default: <parent of repo>\tmp\mq5build\toolchain
  (i.e. D:\DeepSeek_works\tmp\mq5build\toolchain for this workspace).

.PARAMETER InPlace
  Compile the source file where it is (instead of a staged snapshot under ToolDir).
  The .ex5 is still moved into OutDir. Default is staged compilation.

.PARAMETER MaxAttempts
  Maximum MetaEditor launch attempts (startup crash is intermittent). Default: 30.

.PARAMETER AttemptTimeoutSec
  Timeout per attempt. On timeout only that attempt's PID is killed. Default: 40.

.EXIT CODES
  0 = compiled (0 errors; warnings reported)
  1 = setup / precondition error
  2 = compilation errors (see dist\compile.log)
  3 = MetaEditor failed to start (crash/timeout) on every attempt

.EXAMPLE
  powershell -NoProfile -ExecutionPolicy Bypass -File tools\compile.ps1
#>
[CmdletBinding()]
param(
  [string]$Source = '',
  [string]$OutDir = '',
  [string]$InstallDir = 'E:\ICMarkets MT5',
  [string]$ToolDir = '',
  [switch]$InPlace,
  [int]$MaxAttempts = 30,
  [int]$AttemptTimeoutSec = 40
)

$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot
if (-not $Source) { $Source = Join-Path $repoRoot 'src\SMC_Trend_EA.mq5' }
if (-not $OutDir) { $OutDir = Join-Path $repoRoot 'dist' }
if (-not $ToolDir) { $ToolDir = Join-Path (Split-Path -Parent $repoRoot) 'tmp\mq5build\toolchain' }

$Source = [System.IO.Path]::GetFullPath($Source)
$OutDir = [System.IO.Path]::GetFullPath($OutDir)
$ToolDir = [System.IO.Path]::GetFullPath($ToolDir)

function Write-Step([string]$msg) { Write-Host "[compile] $msg" }

if (-not (Test-Path -LiteralPath $Source)) {
  Write-Host "[compile] ERROR: source not found: $Source"
  exit 1
}
$Source = (Get-Item -LiteralPath $Source).FullName
$sourceDir = Split-Path -Parent $Source
$baseName = [System.IO.Path]::GetFileNameWithoutExtension($Source)
if (-not (Test-Path -LiteralPath $OutDir)) { New-Item -ItemType Directory -Path $OutDir -Force | Out-Null }
$logPath = Join-Path $OutDir 'compile.log'
$finalEx5 = Join-Path $OutDir ($baseName + '.ex5')

# Remove stale outputs so a crashed attempt can never look like a success.
foreach ($f in @($finalEx5, $logPath)) {
  if (Test-Path -LiteralPath $f) { Remove-Item -LiteralPath $f -Force -ErrorAction SilentlyContinue }
}

function Read-MeLog([string]$path) {
  if (-not (Test-Path -LiteralPath $path)) { return '' }
  $bytes = [System.IO.File]::ReadAllBytes($path)
  if ($bytes.Length -eq 0) { return '' }
  # MetaEditor writes the log as UTF-16LE with BOM; tolerate UTF-8/ANSI too.
  if ($bytes.Length -ge 2 -and $bytes[0] -eq 0xFF -and $bytes[1] -eq 0xFE) {
    return [System.Text.Encoding]::Unicode.GetString($bytes, 2, $bytes.Length - 2)
  }
  $zeroOdd = 0; $odd = 0
  for ($i = 1; $i -lt [Math]::Min($bytes.Length, 200); $i += 2) { $odd++; if ($bytes[$i] -eq 0) { $zeroOdd++ } }
  if ($odd -gt 0 -and $zeroOdd -gt ($odd * 0.6)) { return [System.Text.Encoding]::Unicode.GetString($bytes).TrimStart([char]0xFEFF) }
  return [System.Text.Encoding]::UTF8.GetString($bytes).TrimStart([char]0xFEFF)
}

# Serialize the whole build (toolchain copy, staging, compile) so concurrent
# invocations cannot overwrite each other's staged snapshot or log.
$mutex = New-Object System.Threading.Mutex($false, 'Local\SMCTrendEA_Compile_v2')
$haveLock = $false
$lockWait = [System.Diagnostics.Stopwatch]::StartNew()
try { $haveLock = $mutex.WaitOne(300000) } catch [System.Threading.AbandonedMutexException] { $haveLock = $true }
if (-not $haveLock) { Write-Host '[compile] ERROR: could not acquire compile mutex within 300s'; exit 1 }
if ($lockWait.Elapsed.TotalSeconds -gt 1) { Write-Host ("[compile] waited {0:N1}s for another compile to finish" -f $lockWait.Elapsed.TotalSeconds) }

$exitCode = 3
$succeeded = $false
$finalText = ''
$attemptUsed = 0
try {
  # ------------------------------------------------------------- toolchain cache
  $exe = Join-Path $ToolDir 'MetaEditor64.exe'
  $installExe = Join-Path $InstallDir 'MetaEditor64.exe'
  if (-not (Test-Path -LiteralPath $installExe)) {
    Write-Host "[compile] ERROR: MetaEditor64.exe not found in install dir: $InstallDir"
    $exitCode = 1
    throw 'setup'
  }
  if (-not (Test-Path -LiteralPath $exe) -or ((Get-Item -LiteralPath $exe).Length -ne (Get-Item -LiteralPath $installExe).Length)) {
    if (-not (Test-Path -LiteralPath $ToolDir)) { New-Item -ItemType Directory -Path $ToolDir -Force | Out-Null }
    Write-Step "copying MetaEditor64.exe from install dir into workspace toolchain: $ToolDir"
    Copy-Item -LiteralPath $installExe -Destination $exe -Force
  }

  # The local portable toolchain needs the standard MQL5 Include library (Trade\Trade.mqh etc.).
  $localInclude = Join-Path $ToolDir 'MQL5\Include'
  $installInclude = Join-Path $InstallDir 'MQL5\Include'
  if (-not (Test-Path -LiteralPath $localInclude) -and (Test-Path -LiteralPath $installInclude)) {
    Write-Step "copying MQL5\Include from install dir into workspace toolchain (read-only source)"
    New-Item -ItemType Directory -Path (Split-Path -Parent $localInclude) -Force | Out-Null
    Copy-Item -LiteralPath $installInclude -Destination $localInclude -Recurse -Force
  }
  foreach ($d in @((Join-Path $ToolDir 'MQL5\Experts'), (Join-Path $ToolDir 'logs'))) {
    if (-not (Test-Path -LiteralPath $d)) { New-Item -ItemType Directory -Path $d -Force | Out-Null }
  }

  # ------------------------------------------------------------- stage source snapshot
  # Unique per-invocation snapshot dir: concurrent/other-agent compiles can never clobber it.
  $stageRoot = Join-Path $ToolDir ('stage_' + $PID + '_' + [guid]::NewGuid().ToString('N').Substring(0, 6))
  if ($InPlace) {
    $compileSrc = $Source
    $compileDir = $sourceDir
  } else {
    $compileDir = Join-Path $stageRoot 'src'
    New-Item -ItemType Directory -Path $compileDir -Force | Out-Null
    # Snapshot all .mq5/.mqh files recursively under the source dir (skip compiled binaries).
    # Skip anything inside our own toolchain/output dir in case the source dir is an ancestor of them.
    $skipPrefixes = @(($ToolDir.TrimEnd('\') + '\'), ($OutDir.TrimEnd('\') + '\'))
    Get-ChildItem -LiteralPath $sourceDir -Recurse -File | Where-Object {
      if ($_.Extension -notin @('.mq5', '.mqh')) { return $false }
      foreach ($pfx in $skipPrefixes) {
        if ($_.FullName.StartsWith($pfx, [System.StringComparison]::OrdinalIgnoreCase)) { return $false }
      }
      return $true
    } | ForEach-Object {
      $rel = $_.FullName.Substring($sourceDir.Length).TrimStart('\')
      $dst = Join-Path $compileDir $rel
      $dstDir = Split-Path -Parent $dst
      if (-not (Test-Path -LiteralPath $dstDir)) { New-Item -ItemType Directory -Path $dstDir -Force | Out-Null }
      Copy-Item -LiteralPath $_.FullName -Destination $dst -Force
    }
    $compileSrc = Join-Path $compileDir ([System.IO.Path]::GetFileName($Source))
  }
  if (-not (Test-Path -LiteralPath $compileSrc)) {
    Write-Host "[compile] ERROR: staged source missing: $compileSrc"
    $exitCode = 1
    throw 'setup'
  }
  $compileEx5 = [System.IO.Path]::ChangeExtension($compileSrc, '.ex5')

  for ($attempt = 1; $attempt -le $MaxAttempts; $attempt++) {
    $attemptUsed = $attempt
    foreach ($f in @($logPath, $compileEx5)) { Remove-Item -LiteralPath $f -Force -ErrorAction SilentlyContinue }
    if (-not (Test-Path -LiteralPath $compileSrc)) {
      # Another non-serialized tool wiped our staged snapshot; re-stage before launching.
      if (-not $InPlace) {
        New-Item -ItemType Directory -Path $compileDir -Force | Out-Null
        Copy-Item -LiteralPath $Source -Destination $compileSrc -Force
        Get-ChildItem -LiteralPath $sourceDir -Recurse -File -Include *.mqh | ForEach-Object { Copy-Item -LiteralPath $_.FullName -Destination (Join-Path $compileDir $_.Name) -Force }
      }
    }
    $cmd = '"' + $exe + '" /portable /compile:"' + $compileSrc + '" /log:"' + $logPath + '"'
    $sw = [System.Diagnostics.Stopwatch]::StartNew()
    $create = $null
    try {
      $create = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{ CommandLine = $cmd; CurrentDirectory = $ToolDir }
    } catch {
      Write-Step "attempt ${attempt}: WMI launch failed: $($_.Exception.Message)"
      Start-Sleep -Milliseconds 400
      continue
    }
    if ($null -eq $create -or [int]$create.ReturnValue -ne 0 -or [int]$create.ProcessId -le 0) {
      Write-Step "attempt ${attempt}: Win32_Process.Create returned $($create.ReturnValue)"
      Start-Sleep -Milliseconds 400
      continue
    }
    $mePid = [int]$create.ProcessId
    $timedOut = $true
    while ($sw.Elapsed.TotalSeconds -lt $AttemptTimeoutSec) {
      Start-Sleep -Milliseconds 150
      if ($null -eq (Get-Process -Id $mePid -ErrorAction SilentlyContinue)) { $timedOut = $false; break }
    }
    $ranSec = [Math]::Round($sw.Elapsed.TotalSeconds, 2)
    if ($timedOut) {
      Write-Step "attempt ${attempt}: pid=$mePid still running after ${AttemptTimeoutSec}s -> killing only pid $mePid"
      try { Stop-Process -Id $mePid -Force -ErrorAction SilentlyContinue } catch { }
      Start-Sleep -Milliseconds 500
    }
    $text = Read-MeLog $logPath
    $hasResult = $text -match 'Result:\s*(\d+)\s+errors?,\s*(\d+)\s+warnings?'
    if ($hasResult -and $text -match '0\s+errors' -and (Test-Path -LiteralPath $compileEx5)) {
      Write-Step "attempt ${attempt}: compiled in ${ranSec}s (pid $mePid)"
      $succeeded = $true
      break
    }
    if ($hasResult -and $text -notmatch '0\s+errors') {
      # A real compiler result (not a startup crash): do not waste retries.
      Write-Step "attempt ${attempt}: compiler reported errors in ${ranSec}s (pid $mePid)"
      $succeeded = $false
      $exitCode = 2
      break
    }
    # No Result line: startup crash (exit -2147483644 / 0x80000004) or empty log.
    Write-Step "attempt ${attempt}: no compiler result (ran ${ranSec}s, pid $mePid) -> retrying"
    Start-Sleep -Milliseconds 300
  }

  $utf8Bom = New-Object System.Text.UTF8Encoding($true)
  if ($succeeded) {
    $text = Read-MeLog $logPath
    # Rewrite staged paths back to the real source paths in the delivered log.
    if (-not $InPlace) { $text = $text.Replace($compileDir, $sourceDir) }
    $text = $text.TrimStart([char]0xFEFF) -replace "`r`n", "`n"
    [System.IO.File]::WriteAllText($logPath, $text, $utf8Bom)
    Copy-Item -LiteralPath $compileEx5 -Destination $finalEx5 -Force
    $finalText = $text
    $exitCode = 0
  } elseif ($exitCode -eq 2) {
    # compile error: keep log (UTF-8) with real paths
    $text = Read-MeLog $logPath
    if (-not $InPlace) { $text = $text.Replace($compileDir, $sourceDir) }
    $text = $text.TrimStart([char]0xFEFF) -replace "`r`n", "`n"
    [System.IO.File]::WriteAllText($logPath, $text, $utf8Bom)
    $finalText = $text
  } else {
    # all attempts crashed/timed out (or setup error)
    if ($exitCode -eq 3) {
      Write-Host "[compile] ERROR: MetaEditor produced no compiler result in $MaxAttempts attempts."
      if (Test-Path -LiteralPath $logPath) {
        $last = Read-MeLog $logPath
        if ($last.Trim().Length -gt 0) {
          if (-not $InPlace) { $last = $last.Replace($compileDir, $sourceDir) }
          [System.IO.File]::WriteAllText($logPath, $last.TrimStart([char]0xFEFF), $utf8Bom)
          $finalText = $last
        } else { Remove-Item -LiteralPath $logPath -Force -ErrorAction SilentlyContinue }
      }
    }
  }
} catch {
  if ($_.Exception.Message -ne 'setup') { Write-Host "[compile] ERROR: $($_.Exception.Message)" }
} finally {
  if ($stageRoot -and (Test-Path -LiteralPath $stageRoot)) {
    try { Remove-Item -LiteralPath $stageRoot -Recurse -Force -ErrorAction SilentlyContinue } catch { }
  }
  if ($haveLock) { try { $mutex.ReleaseMutex() } catch { } }
  try { $mutex.Dispose() } catch { }
}

# ---------------------------------------------------------------- summary
Write-Host "[compile] source : $Source"
Write-Host "[compile] outdir : $OutDir"
Write-Host "[compile] attempts used: $attemptUsed"
if ($finalText) {
  $resultLines = @($finalText -split "`n" | Where-Object { $_ -match 'Result:' })
  $diagLines = @($finalText -split "`n" | Where-Object { $_ -match ':\s*(error|warning)\s+\d+:' } | Select-Object -First 60)
  foreach ($d in $diagLines) { Write-Host "  $($d.Trim())" }
  foreach ($r in $resultLines) { Write-Host "[compile] $($r.Trim())" }
}
if ($exitCode -eq 0) {
  $size = (Get-Item -LiteralPath $finalEx5).Length
  Write-Host "[compile] OK: $finalEx5 ($size bytes), log: $logPath"
} elseif ($exitCode -eq 2) {
  Write-Host "[compile] FAILED: compilation errors; see $logPath"
} elseif ($exitCode -eq 1) {
  Write-Host "[compile] FAILED: setup/precondition error."
} else {
  Write-Host "[compile] FAILED: MetaEditor did not produce a result (startup crash / timeout)."
}
exit $exitCode
