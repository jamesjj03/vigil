param(
    [string]$ConfigDir = (Join-Path $PSScriptRoot "..\config"),
    [string]$DataDir = (Join-Path $PSScriptRoot "..\data"),
    [string]$OutputDir = (Join-Path $PSScriptRoot "..\outputs"),
    [double]$CenterLat = 39.7589,
    [double]$CenterLon = -84.1916,
    [double]$RadiusMi = 180.0,
    [int]$LookbackDays = 45,
    [switch]$Quick,
    [int]$MaxDocs = 250
)

$ErrorActionPreference = "Stop"

& (Join-Path $PSScriptRoot "Import-CityFiberServiceable.ps1") `
    -ConfigDir $ConfigDir `
    -DataDir $DataDir `
    -OutputDir $OutputDir `
    -Append

if (-not $Quick) {
    & (Join-Path $PSScriptRoot "Discover-ArcGisLayers.ps1") `
        -ConfigDir $ConfigDir `
        -OutputDir $OutputDir
}

& (Join-Path $PSScriptRoot "Scan-PublicSourcesFast.ps1") `
    -ConfigDir $ConfigDir `
    -DataDir $DataDir `
    -OutputDir $OutputDir `
    -MaxDocs $(if ($Quick) { 25 } else { [Math]::Min($MaxDocs, 80) })

& (Join-Path $PSScriptRoot "Build-Evidence.ps1") `
    -ConfigDir $ConfigDir `
    -DataDir $DataDir `
    -OutputDir $OutputDir

& (Join-Path $PSScriptRoot "Run-Vigil.ps1") `
    -DataDir $DataDir `
    -OutputDir $OutputDir `
    -CenterLat $CenterLat `
    -CenterLon $CenterLon `
    -RadiusMi $RadiusMi `
    -LookbackDays $LookbackDays

& (Join-Path $PSScriptRoot "Predict-ActivationZones.ps1") `
    -DataDir $DataDir `
    -OutputDir $OutputDir `
    -LookbackDays 60

& (Join-Path $PSScriptRoot "Build-LeadReadiness.ps1") `
    -DataDir $DataDir `
    -OutputDir $OutputDir

& (Join-Path $PSScriptRoot "Build-SourceCoverage.ps1") `
    -ConfigDir $ConfigDir `
    -DataDir $DataDir `
    -OutputDir $OutputDir

& (Join-Path $PSScriptRoot "Build-TurfPackages.ps1") `
    -OutputDir $OutputDir

& (Join-Path $PSScriptRoot "New-AvailabilityQueue.ps1") `
    -ConfigDir $ConfigDir `
    -DataDir $DataDir `
    -OutputDir $OutputDir `
    -MaxAddresses 5000

& (Join-Path $PSScriptRoot "Build-DispatchPrep.ps1") `
    -ConfigDir $ConfigDir `
    -DataDir $DataDir `
    -OutputDir $OutputDir

& (Join-Path $PSScriptRoot "New-RepOutcomeTemplate.ps1") `
    -OutputDir $OutputDir

& (Join-Path $PSScriptRoot "Analyze-FieldOutcomes.ps1") `
    -DataDir $DataDir `
    -OutputDir $OutputDir

& (Join-Path $PSScriptRoot "Build-OperatorDashboard.ps1") `
    -OutputDir $OutputDir
