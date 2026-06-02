param(
    [string]$MarketId = "dayton_oh",
    [switch]$AppendAddresses,
    [string]$ConfigDir = (Join-Path $PSScriptRoot "..\config"),
    [string]$DataDir = (Join-Path $PSScriptRoot "..\data"),
    [string]$OutputDir = (Join-Path $PSScriptRoot "..\outputs")
)

$ErrorActionPreference = "Stop"

& (Join-Path $PSScriptRoot "Import-AddressBaseLayer.ps1") `
    -ConfigDir $ConfigDir `
    -DataDir $DataDir `
    -OutputDir $OutputDir `
    -MarketId $MarketId `
    -Append:$AppendAddresses

& (Join-Path $PSScriptRoot "Discover-ArcGisLayers.ps1") `
    -ConfigDir $ConfigDir `
    -OutputDir $OutputDir

& (Join-Path $PSScriptRoot "Run-All.ps1") `
    -ConfigDir $ConfigDir `
    -DataDir $DataDir `
    -OutputDir $OutputDir
