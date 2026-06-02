param(
    [string]$ConfigDir = (Join-Path $PSScriptRoot "..\config"),
    [string]$DataDir = (Join-Path $PSScriptRoot "..\data"),
    [string]$OutputDir = (Join-Path $PSScriptRoot "..\outputs"),
    [string]$DbPath = (Join-Path $PSScriptRoot "..\data\vigil.db"),
    [double]$RadiusMi = 250.0,
    [int]$ExportLimit = 0,
    [switch]$SkipAddressBackfill,
    [switch]$SkipSourceScan,
    [switch]$SkipMarketQuality,
    [switch]$SkipParcelImport
)

$ErrorActionPreference = "Stop"

if (-not $SkipAddressBackfill) {
    & (Join-Path $PSScriptRoot "Run-AddressUniverseBackfill.ps1") `
        -RadiusMi $RadiusMi `
        -TileOrder random `
        -BatchTiles 120 `
        -BatchNewRows 75000 `
        -ExportLimit $ExportLimit `
        -MaxBatches 1 `
        -MaxHours 1.25
}

if (-not $SkipSourceScan) {
    & (Join-Path $PSScriptRoot "Scan-PublicSourcesFast.ps1") `
        -MaxDocs 30

    & (Join-Path $PSScriptRoot "Build-Evidence.ps1")
}

& (Join-Path $PSScriptRoot "Run-DispatchRefresh.ps1") `
    -ConfigDir $ConfigDir `
    -DataDir $DataDir `
    -OutputDir $OutputDir `
    -DbPath $DbPath `
    -RadiusMi $RadiusMi `
    -ExportLimit $ExportLimit `
    -DispatchStrategy coverage_random `
    -SkipMarketQuality:$SkipMarketQuality `
    -SkipParcelImport:$SkipParcelImport

& (Join-Path $PSScriptRoot "Build-DataSpine.ps1") `
    -ConfigDir $ConfigDir `
    -DataDir $DataDir `
    -OutputDir $OutputDir `
    -DbPath $DbPath `
    -RadiusMi $RadiusMi
