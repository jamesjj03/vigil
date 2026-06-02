param(
    [string]$DataDir = (Join-Path $PSScriptRoot "..\data"),
    [string]$OutputDir = (Join-Path $PSScriptRoot "..\outputs"),
    [string]$DbPath = (Join-Path $PSScriptRoot "..\data\vigil.db"),
    [int]$CellPrecision = 2,
    [int]$MinAddresses = 25
)

$ErrorActionPreference = "Stop"

$scriptPath = Join-Path $PSScriptRoot "..\vigil\build_neighborhood_clearance.py"
$args = @(
    $scriptPath,
    "--data-dir", $DataDir,
    "--output-dir", $OutputDir,
    "--db-path", $DbPath,
    "--cell-precision", $CellPrecision,
    "--min-addresses", $MinAddresses
)

python @args
