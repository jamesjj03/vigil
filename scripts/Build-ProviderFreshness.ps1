param(
    [string]$DataDir = (Join-Path $PSScriptRoot "..\data"),
    [string]$OutputDir = (Join-Path $PSScriptRoot "..\outputs"),
    [string]$DbPath = (Join-Path $PSScriptRoot "..\data\vigil.db"),
    [int]$MaxPerProvider = 100000,
    [int]$MaxCandidates = 300000,
    [switch]$UseDbAddresses,
    [double]$StaleHours = 24.0
)

$ErrorActionPreference = "Stop"

$scriptPath = Join-Path $PSScriptRoot "..\vigil\build_provider_freshness.py"
$args = @(
    $scriptPath,
    "--data-dir", $DataDir,
    "--output-dir", $OutputDir,
    "--db-path", $DbPath,
    "--max-per-provider", $MaxPerProvider,
    "--max-candidates", $MaxCandidates,
    "--stale-hours", $StaleHours
)
if ($UseDbAddresses) {
    $args += "--use-db-addresses"
}

python @args
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
