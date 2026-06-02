param(
    [string]$DataDir = (Join-Path $PSScriptRoot "..\data"),
    [string]$OutputDir = (Join-Path $PSScriptRoot "..\outputs"),
    [string]$DbPath = (Join-Path $PSScriptRoot "..\data\vigil.db"),
    [string]$JobCsv = (Join-Path $PSScriptRoot "..\outputs\max_data_jobs.csv"),
    [int]$Limit = 2000,
    [double]$RadiusMi = 250.0,
    [switch]$Execute,
    [switch]$ExecuteAddressBackfill,
    [switch]$RefreshAfterExecute
)

$ErrorActionPreference = "Stop"

if (-not (Test-Path $JobCsv)) {
    & (Join-Path $PSScriptRoot "Build-DataSpine.ps1") `
        -DataDir $DataDir `
        -OutputDir $OutputDir `
        -DbPath $DbPath `
        -RadiusMi $RadiusMi
}

$scriptPath = Join-Path $PSScriptRoot "..\vigil\run_max_data_jobs.py"
$args = @(
    $scriptPath,
    "--data-dir", $DataDir,
    "--output-dir", $OutputDir,
    "--scripts-dir", $PSScriptRoot,
    "--db-path", $DbPath,
    "--job-csv", $JobCsv,
    "--limit", $Limit,
    "--radius-mi", $RadiusMi
)

if ($Execute) { $args += "--execute" }
if ($ExecuteAddressBackfill) { $args += "--execute-address-backfill" }
if ($RefreshAfterExecute) { $args += "--refresh-after-execute" }

python @args
