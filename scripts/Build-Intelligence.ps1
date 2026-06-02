param(
    [string]$DbPath = (Join-Path $PSScriptRoot "..\data\vigil.db"),
    [string]$ConfigDir = (Join-Path $PSScriptRoot "..\config"),
    [string]$DataDir = (Join-Path $PSScriptRoot "..\data"),
    [string]$OutputDir = (Join-Path $PSScriptRoot "..\outputs"),
    [string]$MarketId = "dayton_oh",
    [double]$CenterLat = 39.7589,
    [double]$CenterLon = -84.1916,
    [double]$RadiusMi = 250.0,
    [int]$LookbackDays = 45,
    [int]$ExportLimit = 0,
    [int]$RepCount = 10,
    [int]$AddressesPerRep = 100,
    [int]$AvailabilityAddressLimit = 100000,
    [ValidateSet("coverage","coverage_random","nearest","score")]
    [string]$DispatchStrategy = "coverage_random",
    [int]$RandomSeed = 0,
    [switch]$SkipAddressCsvImport,
    [switch]$ExportAddressCsv
)

$ErrorActionPreference = "Stop"

$scriptPath = Join-Path $PSScriptRoot "..\vigil\build_intelligence.py"
$args = @(
    $scriptPath,
    "--db-path", $DbPath,
    "--config-dir", $ConfigDir,
    "--data-dir", $DataDir,
    "--output-dir", $OutputDir,
    "--market-id", $MarketId,
    "--center-lat", $CenterLat,
    "--center-lon", $CenterLon,
    "--radius-mi", $RadiusMi,
    "--lookback-days", $LookbackDays,
    "--export-limit", $ExportLimit,
    "--rep-count", $RepCount,
    "--addresses-per-rep", $AddressesPerRep,
    "--availability-address-limit", $AvailabilityAddressLimit,
    "--dispatch-strategy", $DispatchStrategy,
    "--random-seed", $RandomSeed
)
if ($SkipAddressCsvImport) {
    $args += "--skip-address-csv-import"
}
if ($ExportAddressCsv) {
    $args += "--export-address-csv"
}

python @args
