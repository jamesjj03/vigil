param(
    [string]$OutputDir = (Join-Path $PSScriptRoot "..\outputs"),
    [int]$LimitPerProvider = 100000,
    [int]$BatchSize = 250,
    [switch]$SkipProbe
)

$ErrorActionPreference = "Stop"

$scriptPath = Join-Path $PSScriptRoot "..\vigil\provider_check_runner.py"
$args = @(
    $scriptPath,
    "--output-dir", $OutputDir,
    "--limit-per-provider", $LimitPerProvider,
    "--batch-size", $BatchSize
)
if ($SkipProbe) {
    $args += "--skip-probe"
}

python @args
