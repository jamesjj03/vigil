param(
    [string]$InputPath = (Join-Path $PSScriptRoot "..\data\parcel_exports"),
    [string]$AddressCsv = (Join-Path $PSScriptRoot "..\data\addresses.csv"),
    [string]$OutputCsv = (Join-Path $PSScriptRoot "..\data\parcel_assessments.csv"),
    [string]$DbPath = (Join-Path $PSScriptRoot "..\data\vigil.db"),
    [switch]$NoDb
)

$ErrorActionPreference = "Stop"

$scriptPath = Join-Path $PSScriptRoot "..\vigil\import_parcel_csv.py"
$args = @(
    $scriptPath,
    "--input", $InputPath,
    "--addresses-csv", $AddressCsv,
    "--output-csv", $OutputCsv,
    "--db-path", $DbPath
)
if ($NoDb) { $args += "--no-db" }

python @args
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
