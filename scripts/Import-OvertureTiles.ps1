param(
    [string]$DbPath = (Join-Path $PSScriptRoot "..\data\vigil.db"),
    [string]$AddressCsv = (Join-Path $PSScriptRoot "..\data\addresses.csv"),
    [string]$MarketId = "dayton_oh",
    [double]$CenterLat = 39.7589,
    [double]$CenterLon = -84.1916,
    [double]$RadiusMi = 180.0,
    [double]$TileDeg = 0.10,
    [int]$MaxTiles = 25,
    [int]$MaxNewRows = 10000,
    [ValidateSet("distance","far","least_attempts","random","random_seeded")]
    [string]$TileOrder = "distance",
    [int]$RandomSeed = 0,
    [int]$ConnectTimeoutSec = 30,
    [int]$RequestTimeoutSec = 90,
    [switch]$ExportCsv,
    [int]$ExportLimit = 25000
)

$ErrorActionPreference = "Stop"

$scriptPath = Join-Path $PSScriptRoot "..\vigil\import_overture_tiles.py"
$args = @(
    $scriptPath,
    "--db-path", $DbPath,
    "--address-csv", $AddressCsv,
    "--market-id", $MarketId,
    "--center-lat", $CenterLat,
    "--center-lon", $CenterLon,
    "--radius-mi", $RadiusMi,
    "--tile-deg", $TileDeg,
    "--max-tiles", $MaxTiles,
    "--max-new-rows", $MaxNewRows,
    "--tile-order", $TileOrder,
    "--random-seed", $RandomSeed,
    "--connect-timeout", $ConnectTimeoutSec,
    "--request-timeout", $RequestTimeoutSec
)
if ($ExportCsv) {
    $args += "--export-csv"
    $args += @("--export-limit", $ExportLimit)
}

python @args
