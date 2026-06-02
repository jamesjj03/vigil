param(
    [string]$OutputDir = (Join-Path $PSScriptRoot "..\outputs"),
    [int]$MaxZones = 500,
    [int]$MaxDoorsPerZone = 25
)

$ErrorActionPreference = "Stop"

$scriptPath = Join-Path $PSScriptRoot "..\vigil\build_frontier_install_zones.py"
$args = @(
    $scriptPath,
    "--output-dir", $OutputDir,
    "--max-zones", $MaxZones,
    "--max-doors-per-zone", $MaxDoorsPerZone
)

python @args
