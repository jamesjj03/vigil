param(
    [string]$LayerUrl = "https://gis.mcohio.org/server/rest/services/VantagePoints/AUDGIS_B1/MapServer/7",
    [string]$SourceId = "mcohio_auditor_parcels",
    [string]$Where = "SDE.mc_parcel_polygon.LOC_ZIP LIKE '454%'",
    [string]$OutFields = "",
    [string]$AddressesCsv = (Join-Path $PSScriptRoot "..\data\addresses.csv"),
    [string]$OutputCsv = (Join-Path $PSScriptRoot "..\data\parcel_assessments.csv"),
    [string]$SummaryCsv = (Join-Path $PSScriptRoot "..\outputs\arcgis_parcel_import_summary.csv"),
    [string]$DbPath = (Join-Path $PSScriptRoot "..\data\vigil.db"),
    [string]$MatchZipPrefix = "454",
    [int]$PageSize = 2000,
    [int]$MaxRows = 0,
    [switch]$NoDb
)

$ErrorActionPreference = "Stop"

$scriptPath = Join-Path $PSScriptRoot "..\vigil\import_arcgis_parcels.py"
$args = @(
    $scriptPath,
    "--layer-url", $LayerUrl,
    "--source-id", $SourceId,
    "--where", $Where,
    "--addresses-csv", $AddressesCsv,
    "--output-csv", $OutputCsv,
    "--summary-csv", $SummaryCsv,
    "--db-path", $DbPath,
    "--match-zip-prefix", $MatchZipPrefix,
    "--page-size", $PageSize,
    "--max-rows", $MaxRows
)

if (-not [string]::IsNullOrWhiteSpace($OutFields)) {
    $args += @("--out-fields", $OutFields)
}

if ($NoDb) {
    $args += "--no-db"
}

python @args
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
