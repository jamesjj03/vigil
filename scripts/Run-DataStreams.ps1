param(
    [string]$OutputDir = (Join-Path $PSScriptRoot "..\outputs"),
    [double]$RadiusMi = 250.0,
    [int]$ProviderQueueSize = 100000,
    [int]$MaxDocs = 120,
    [int]$ParallelWorkers = 4,
    [int]$TimeoutSec = 1200,
    [int]$SleepSec = 300,
    [string]$Only = "",
    [switch]$Once,
    [switch]$Loop,
    [switch]$Force,
    [switch]$IncludeHeavy,
    [switch]$SkipHeavy
)

$ErrorActionPreference = "Stop"

$scriptPath = Join-Path $PSScriptRoot "..\vigil\run_data_streams.py"
$args = @(
    $scriptPath,
    "--output-dir", $OutputDir,
    "--radius-mi", $RadiusMi,
    "--provider-queue-size", $ProviderQueueSize,
    "--max-docs", $MaxDocs,
    "--parallel-workers", $ParallelWorkers,
    "--timeout-sec", $TimeoutSec,
    "--sleep-sec", $SleepSec
)

if ($Only.Trim()) {
    $args += @("--only", $Only)
}
if ($Loop) {
    $args += "--loop"
} else {
    $args += "--once"
}
if ($Force) { $args += "--force" }
if ($SkipHeavy -or -not $IncludeHeavy) { $args += "--skip-heavy" }

python @args
