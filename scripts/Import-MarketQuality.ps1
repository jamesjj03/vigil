param(
    [string]$AddressCsv = (Join-Path $PSScriptRoot "..\data\addresses.csv"),
    [string]$OutputCsv = (Join-Path $PSScriptRoot "..\data\market_quality.csv"),
    [string]$DbPath = (Join-Path $PSScriptRoot "..\data\vigil.db"),
    [string]$Vintages = "2024,2023,2022",
    [string]$ApiKey = $env:CENSUS_API_KEY,
    [switch]$UseDbZips,
    [switch]$NoDb
)

$ErrorActionPreference = "Stop"

$scriptPath = Join-Path $PSScriptRoot "..\vigil\import_market_quality.py"
$args = @(
    $scriptPath,
    "--addresses-csv", $AddressCsv,
    "--output-csv", $OutputCsv,
    "--db-path", $DbPath,
    "--vintages", $Vintages
)
if (-not [string]::IsNullOrWhiteSpace($ApiKey)) {
    $args += @("--api-key", $ApiKey)
}
if ($UseDbZips) { $args += "--use-db-zips" }
if ($NoDb) { $args += "--no-db" }

python @args
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
