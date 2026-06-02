param(
    [string]$DataDir = (Join-Path $PSScriptRoot "..\data"),
    [string]$OutputDir = (Join-Path $PSScriptRoot "..\outputs"),
    [int]$MaxPerProvider = 100000,
    [int]$MaxProfiles = 120000
)

$ErrorActionPreference = "Stop"

& (Join-Path $PSScriptRoot "Import-ProviderResults.ps1") `
    -InputPath (Join-Path $DataDir "provider_exports") `
    -AvailabilityCsv (Join-Path $DataDir "availability_checks.csv") `
    -CaptureCsv (Join-Path $DataDir "provider_result_captures.csv") `
    -OutputDir $OutputDir `
    -SummaryCsv (Join-Path $OutputDir "provider_result_import_summary.csv")

& (Join-Path $PSScriptRoot "Build-ProviderFreshness.ps1") `
    -DataDir $DataDir `
    -OutputDir $OutputDir `
    -MaxPerProvider $MaxPerProvider

& (Join-Path $PSScriptRoot "Build-ProviderCheckPlan.ps1") `
    -OutputDir $OutputDir `
    -LimitPerProvider $MaxPerProvider `
    -SkipProbe

& (Join-Path $PSScriptRoot "Build-UniverseProfiles.ps1") `
    -DataDir $DataDir `
    -OutputDir $OutputDir `
    -MaxProfiles $MaxProfiles

& (Join-Path $PSScriptRoot "Discover-FrontierPublicSignals.ps1") `
    -DataDir $DataDir `
    -OutputDir $OutputDir
& (Join-Path $PSScriptRoot "Build-FrontierInstallZones.ps1") -OutputDir $OutputDir
& (Join-Path $PSScriptRoot "Build-TurfPackages.ps1") -OutputDir $OutputDir
& (Join-Path $PSScriptRoot "Build-OperatorDashboard.ps1") -OutputDir $OutputDir
