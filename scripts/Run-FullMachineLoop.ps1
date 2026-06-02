param(
    [string]$ConfigDir = (Join-Path $PSScriptRoot "..\config"),
    [string]$DataDir = (Join-Path $PSScriptRoot "..\data"),
    [string]$OutputDir = (Join-Path $PSScriptRoot "..\outputs"),
    [string]$DbPath = (Join-Path $PSScriptRoot "..\data\vigil.db"),
    [double]$RadiusMi = 250.0,
    [int]$AddressWorkers = 8,
    [int]$AddressBatchTiles = 600,
    [int]$AddressBatchesPerCycle = 2,
    [int]$ProviderQueueSize = 100000,
    [int]$ExportLimit = 0,
    [switch]$SkipAddressBackfill,
    [switch]$SkipSourceScan,
    [switch]$SkipMarketQuality,
    [switch]$SkipParcelImport,
    [switch]$Once
)

$ErrorActionPreference = "Stop"
$logDir = Join-Path $OutputDir "loop_logs"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null

function Invoke-Logged {
    param([string]$Name, [scriptblock]$Block)
    $stamp = Get-Date -Format "yyyyMMdd-HHmmss"
    $logPath = Join-Path $logDir "$stamp-full-$Name.log"
    Write-Host "[$((Get-Date).ToString("s"))] Starting $Name"
    & $Block *>&1 | Tee-Object -FilePath $logPath
    Write-Host "[$((Get-Date).ToString("s"))] Finished $Name"
}

do {
    if (-not $SkipAddressBackfill) {
        Invoke-Logged "address-backfill-fast" {
            & (Join-Path $PSScriptRoot "Run-AddressUniverseBackfillFast.ps1") `
                -DbPath $DbPath `
                -AddressCsv (Join-Path $DataDir "addresses.csv") `
                -RadiusMi $RadiusMi `
                -BatchTiles $AddressBatchTiles `
                -Workers $AddressWorkers `
                -MaxBatches $AddressBatchesPerCycle `
                -MaxHours 4 `
                -ExportLimit $ExportLimit
        }
    }

    Invoke-Logged "provider-imports" {
        & (Join-Path $PSScriptRoot "Import-ProviderResults.ps1") `
            -InputPath (Join-Path $DataDir "provider_exports") `
            -AvailabilityCsv (Join-Path $DataDir "availability_checks.csv")
    }

    Invoke-Logged "dispatch-refresh" {
        & (Join-Path $PSScriptRoot "Run-DispatchRefresh.ps1") `
            -ConfigDir $ConfigDir `
            -DataDir $DataDir `
            -OutputDir $OutputDir `
            -DbPath $DbPath `
            -RadiusMi $RadiusMi `
            -ExportLimit $ExportLimit `
            -MaxQueueAddresses $ProviderQueueSize `
            -DispatchStrategy coverage_random `
            -SkipWarehouseInit `
            -SkipAddressCsvImport `
            -SkipMarketQuality:$SkipMarketQuality `
            -SkipParcelImport:$SkipParcelImport
    }

    Invoke-Logged "magic-provider-template" {
        & (Join-Path $PSScriptRoot "Build-MagicMachine.ps1") `
            -DataDir $DataDir `
            -OutputDir $OutputDir
        & (Join-Path $PSScriptRoot "Build-ProviderCheckPlan.ps1") `
            -OutputDir $OutputDir `
            -LimitPerProvider $ProviderQueueSize
    }

    if (-not $SkipSourceScan) {
        Invoke-Logged "source-scan" {
            & (Join-Path $PSScriptRoot "Scan-PublicSourcesFast.ps1") -MaxDocs 30
            & (Join-Path $PSScriptRoot "Build-Evidence.ps1")
            & (Join-Path $PSScriptRoot "Build-DataSpine.ps1") `
                -ConfigDir $ConfigDir `
                -DataDir $DataDir `
                -OutputDir $OutputDir `
                -DbPath $DbPath `
                -RadiusMi $RadiusMi
        }
    }

    Invoke-Logged "operator-dashboard" {
        & (Join-Path $PSScriptRoot "Build-OperatorDashboard.ps1") -OutputDir $OutputDir
    }

    if (-not $Once) {
        Start-Sleep -Seconds 300
    }
} while (-not $Once)
