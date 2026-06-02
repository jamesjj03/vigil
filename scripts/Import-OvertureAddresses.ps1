param(
    [string]$DataDir = (Join-Path $PSScriptRoot "..\data"),
    [string]$OutputDir = (Join-Path $PSScriptRoot "..\outputs"),
    [double]$CenterLat = 39.7589,
    [double]$CenterLon = -84.1916,
    [double]$RadiusMi = 180.0,
    [int]$MaxRows = 1000,
    [int]$ConnectTimeoutSec = 30,
    [int]$RequestTimeoutSec = 90
)

$ErrorActionPreference = "Stop"

New-Item -ItemType Directory -Force -Path $DataDir, $OutputDir | Out-Null

$scriptPath = Join-Path $PSScriptRoot "..\vigil\import_overture_addresses.py"
python $scriptPath `
    --data-dir $DataDir `
    --output-dir $OutputDir `
    --center-lat $CenterLat `
    --center-lon $CenterLon `
    --radius-mi $RadiusMi `
    --max-rows $MaxRows `
    --connect-timeout $ConnectTimeoutSec `
    --request-timeout $RequestTimeoutSec
