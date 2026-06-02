param(
    [string]$ConfigDir = (Join-Path $PSScriptRoot "..\config"),
    [string]$DataDir = (Join-Path $PSScriptRoot "..\data"),
    [string]$OutputDir = (Join-Path $PSScriptRoot "..\outputs"),
    [string]$DbPath = (Join-Path $PSScriptRoot "..\data\vigil.db"),
    [double]$CenterLat = 39.7589,
    [double]$CenterLon = -84.1916,
    [double]$RadiusMi = 180.0,
    [int]$LookbackDays = 45,
    [int]$ExportLimit = 0,
    [int]$MaxQueueAddresses = 100000,
    [int]$RepCount = 10,
    [int]$AddressesPerRep = 100,
    [ValidateSet("coverage","coverage_random","nearest","score")]
    [string]$DispatchStrategy = "coverage_random",
    [switch]$SkipWarehouseInit,
    [switch]$SkipAddressCsvImport,
    [switch]$SkipMarketQuality,
    [switch]$SkipParcelImport
)

$ErrorActionPreference = "Stop"

if (-not $SkipWarehouseInit) {
    & python (Join-Path $PSScriptRoot "..\vigil\init_warehouse.py") `
        --db-path $DbPath `
        --address-csv (Join-Path $DataDir "addresses.csv") `
        --export `
        --export-limit $ExportLimit
}

if (-not $SkipMarketQuality) {
    try {
        & (Join-Path $PSScriptRoot "Import-MarketQuality.ps1") `
            -AddressCsv (Join-Path $DataDir "addresses.csv") `
            -OutputCsv (Join-Path $DataDir "market_quality.csv") `
            -DbPath $DbPath
    } catch {
        Write-Warning "Market quality import failed; continuing with existing data if present. $($_.Exception.Message)"
    }
}

if (-not $SkipParcelImport) {
    try {
        & (Join-Path $PSScriptRoot "Import-ParcelCsv.ps1") `
            -InputPath (Join-Path $DataDir "parcel_exports") `
            -AddressCsv (Join-Path $DataDir "addresses.csv") `
            -OutputCsv (Join-Path $DataDir "parcel_assessments.csv") `
            -DbPath $DbPath
    } catch {
        Write-Warning "Parcel import failed; continuing with existing data if present. $($_.Exception.Message)"
    }
}

& (Join-Path $PSScriptRoot "Build-Intelligence.ps1") `
    -DbPath $DbPath `
    -ConfigDir $ConfigDir `
    -DataDir $DataDir `
    -OutputDir $OutputDir `
    -CenterLat $CenterLat `
    -CenterLon $CenterLon `
    -RadiusMi $RadiusMi `
    -LookbackDays $LookbackDays `
    -ExportLimit $ExportLimit `
    -RepCount $RepCount `
    -AddressesPerRep $AddressesPerRep `
    -AvailabilityAddressLimit $MaxQueueAddresses `
    -DispatchStrategy $DispatchStrategy `
    -SkipAddressCsvImport:$SkipAddressCsvImport

& (Join-Path $PSScriptRoot "Build-ProviderFreshness.ps1") `
    -DataDir $DataDir `
    -OutputDir $OutputDir `
    -DbPath $DbPath `
    -MaxPerProvider $MaxQueueAddresses `
    -UseDbAddresses

& (Join-Path $PSScriptRoot "Build-UniverseProfiles.ps1") `
    -DataDir $DataDir `
    -OutputDir $OutputDir `
    -DbPath $DbPath

& (Join-Path $PSScriptRoot "Predict-ActivationZones.ps1") `
    -DataDir $DataDir `
    -OutputDir $OutputDir `
    -LookbackDays 60

& (Join-Path $PSScriptRoot "Build-SourceCoverage.ps1") `
    -ConfigDir $ConfigDir `
    -DataDir $DataDir `
    -OutputDir $OutputDir

& (Join-Path $PSScriptRoot "Build-TurfPackages.ps1") `
    -OutputDir $OutputDir

& (Join-Path $PSScriptRoot "Build-MagicMachine.ps1") `
    -DataDir $DataDir `
    -OutputDir $OutputDir

& (Join-Path $PSScriptRoot "Build-NeighborhoodClearance.ps1") `
    -DataDir $DataDir `
    -OutputDir $OutputDir `
    -DbPath $DbPath

& (Join-Path $PSScriptRoot "Build-DataSpine.ps1") `
    -ConfigDir $ConfigDir `
    -DataDir $DataDir `
    -OutputDir $OutputDir `
    -DbPath $DbPath `
    -CenterLat $CenterLat `
    -CenterLon $CenterLon `
    -RadiusMi $RadiusMi

& (Join-Path $PSScriptRoot "New-RepOutcomeTemplate.ps1") `
    -OutputDir $OutputDir

& (Join-Path $PSScriptRoot "Analyze-FieldOutcomes.ps1") `
    -DataDir $DataDir `
    -OutputDir $OutputDir

& (Join-Path $PSScriptRoot "Build-OperatorDashboard.ps1") `
    -OutputDir $OutputDir
