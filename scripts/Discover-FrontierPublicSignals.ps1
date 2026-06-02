param(
    [string]$ConfigDir = (Join-Path $PSScriptRoot "..\config"),
    [string]$DataDir = (Join-Path $PSScriptRoot "..\data"),
    [string]$OutputDir = (Join-Path $PSScriptRoot "..\outputs"),
    [int]$TimeoutSec = 20
)

$ErrorActionPreference = "Stop"

$scriptPath = Join-Path $PSScriptRoot "..\vigil\discover_frontier_public_signals.py"
$args = @(
    $scriptPath,
    "--config-dir", $ConfigDir,
    "--data-dir", $DataDir,
    "--output-dir", $OutputDir,
    "--timeout-sec", $TimeoutSec
)

python @args
