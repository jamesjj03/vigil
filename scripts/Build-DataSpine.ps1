param(
    [string]$ConfigDir = (Join-Path $PSScriptRoot "..\config"),
    [string]$DataDir = (Join-Path $PSScriptRoot "..\data"),
    [string]$OutputDir = (Join-Path $PSScriptRoot "..\outputs"),
    [string]$DbPath = (Join-Path $PSScriptRoot "..\data\vigil.db"),
    [double]$CenterLat = 39.7589,
    [double]$CenterLon = -84.1916,
    [double]$RadiusMi = 250.0,
    [double]$CellDeg = 0.05,
    [int]$MaxJobs = 2000
)

$ErrorActionPreference = "Stop"

$scriptPath = Join-Path $PSScriptRoot "..\vigil\build_data_spine.py"
$args = @(
    $scriptPath,
    "--config-dir", $ConfigDir,
    "--data-dir", $DataDir,
    "--output-dir", $OutputDir,
    "--db-path", $DbPath,
    "--center-lat", $CenterLat,
    "--center-lon", $CenterLon,
    "--radius-mi", $RadiusMi,
    "--cell-deg", $CellDeg,
    "--max-jobs", $MaxJobs
)

python @args
