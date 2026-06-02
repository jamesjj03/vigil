param(
    [string]$DbPath = (Join-Path $PSScriptRoot "..\data\vigil.db"),
    [string]$AddressCsv = (Join-Path $PSScriptRoot "..\data\addresses.csv"),
    [switch]$Export,
    [int]$ExportLimit = 0
)

$ErrorActionPreference = "Stop"

$scriptPath = Join-Path $PSScriptRoot "..\vigil\init_warehouse.py"
$args = @(
    $scriptPath,
    "--db-path", $DbPath,
    "--address-csv", $AddressCsv
)
if ($Export) {
    $args += "--export"
    if ($ExportLimit -gt 0) {
        $args += @("--export-limit", $ExportLimit)
    }
}

python @args
