param(
    [string]$LogDir = (Join-Path $PSScriptRoot "..\outputs\loop_logs"),
    [double]$RadiusMi = 250.0,
    [int]$AddressBatchMinutes = 90,
    [int]$DispatchRefreshMinutes = 180,
    [int]$SourceScanMinutes = 360,
    [int]$BatchTiles = 120,
    [int]$BatchNewRows = 75000,
    [int]$ExportLimit = 0,
    [switch]$SyncSupabase,
    [switch]$Once
)

$ErrorActionPreference = "Stop"
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null

$lastAddress = [datetime]::MinValue
$lastDispatch = [datetime]::MinValue
$lastSource = [datetime]::MinValue

function Invoke-Logged {
    param([string]$Name, [scriptblock]$Block)
    $stamp = Get-Date -Format "yyyyMMdd-HHmmss"
    $logPath = Join-Path $LogDir "$stamp-$Name.log"
    Write-Host "[$((Get-Date).ToString("s"))] Starting $Name"
    try {
        & $Block *>&1 | Tee-Object -FilePath $logPath
        Write-Host "[$((Get-Date).ToString("s"))] Finished $Name"
    } catch {
        "ERROR: $($_.Exception.Message)" | Tee-Object -FilePath $logPath -Append
        Write-Warning "$Name failed: $($_.Exception.Message)"
    }
}

do {
    $now = Get-Date

    if (($now - $lastAddress).TotalMinutes -ge $AddressBatchMinutes) {
        $lastAddress = $now
        Invoke-Logged "address-backfill" {
            & (Join-Path $PSScriptRoot "Run-AddressUniverseBackfill.ps1") `
                -RadiusMi $RadiusMi `
                -TileOrder random `
                -BatchTiles $BatchTiles `
                -BatchNewRows $BatchNewRows `
                -ExportLimit $ExportLimit `
                -MaxBatches 1 `
                -MaxHours 1.25
        }
    }

    if (($now - $lastDispatch).TotalMinutes -ge $DispatchRefreshMinutes) {
        $lastDispatch = $now
        Invoke-Logged "dispatch-refresh" {
            & (Join-Path $PSScriptRoot "Run-DispatchRefresh.ps1") `
                -RadiusMi $RadiusMi `
                -ExportLimit $ExportLimit `
                -DispatchStrategy coverage_random `
                -SkipMarketQuality `
                -SkipParcelImport
        }
        Invoke-Logged "data-spine" {
            & (Join-Path $PSScriptRoot "Build-DataSpine.ps1") `
                -RadiusMi $RadiusMi
        }
        if ($SyncSupabase) {
            Invoke-Logged "supabase-sync" {
                & (Join-Path $PSScriptRoot "Sync-Supabase.ps1")
            }
        }
    }

    if (($now - $lastSource).TotalMinutes -ge $SourceScanMinutes) {
        $lastSource = $now
        Invoke-Logged "source-scan" {
            & (Join-Path $PSScriptRoot "Scan-PublicSourcesFast.ps1") `
                -MaxDocs 30
            & (Join-Path $PSScriptRoot "Build-Evidence.ps1")
            & (Join-Path $PSScriptRoot "Build-DataSpine.ps1") `
                -RadiusMi $RadiusMi
        }
    }

    if (-not $Once) {
        Start-Sleep -Seconds 60
    }
} while (-not $Once)
