param(
    [string]$DbPath = (Join-Path $PSScriptRoot "..\data\vigil.db"),
    [string]$AddressCsv = (Join-Path $PSScriptRoot "..\data\addresses.csv"),
    [string]$MarketId = "dayton_oh",
    [double]$CenterLat = 39.7589,
    [double]$CenterLon = -84.1916,
    [double]$RadiusMi = 180.0,
    [double]$TileDeg = 0.10,
    [ValidateSet("distance","far","least_attempts","random","random_seeded")]
    [string]$TileOrder = "random",
    [int]$RandomSeed = 0,
    [int]$BatchTiles = 100,
    [int]$BatchNewRows = 50000,
    [int]$ExportLimit = 250000,
    [int]$MaxBatches = 10,
    [double]$MaxHours = 3.0,
    [int]$BatchTimeoutMinutes = 75,
    [int]$RequestTimeoutSec = 120,
    [switch]$RefreshDispatch
)

$ErrorActionPreference = "Stop"

$started = Get-Date
$deadline = $started.AddHours($MaxHours)
$batch = 0
$logDir = Join-Path $PSScriptRoot "..\outputs\loop_logs"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null

function Invoke-TileBatch {
    param([int]$BatchNumber)

    $seed = if ($RandomSeed -gt 0) { $RandomSeed + $BatchNumber } else { 0 }
    $scriptPath = Join-Path $PSScriptRoot "..\vigil\import_overture_tiles.py"
    $pyArgs = @(
        $scriptPath,
        "--db-path", $DbPath,
        "--address-csv", $AddressCsv,
        "--market-id", $MarketId,
        "--center-lat", $CenterLat,
        "--center-lon", $CenterLon,
        "--radius-mi", $RadiusMi,
        "--tile-deg", $TileDeg,
        "--tile-order", $TileOrder,
        "--random-seed", $seed,
        "--max-tiles", $BatchTiles,
        "--max-new-rows", $BatchNewRows,
        "--request-timeout", $RequestTimeoutSec,
        "--export-csv",
        "--export-limit", $ExportLimit
    )

    $stamp = Get-Date -Format "yyyyMMdd-HHmmss"
    $stdoutPath = Join-Path $logDir "$stamp-address-batch-$BatchNumber.out.log"
    $stderrPath = Join-Path $logDir "$stamp-address-batch-$BatchNumber.err.log"
    $process = Start-Process -FilePath "python" -ArgumentList $pyArgs -RedirectStandardOutput $stdoutPath -RedirectStandardError $stderrPath -PassThru -WindowStyle Hidden
    $batchDeadline = (Get-Date).AddMinutes($BatchTimeoutMinutes)
    while (-not $process.HasExited -and (Get-Date) -lt $batchDeadline) {
        Start-Sleep -Seconds 5
        $process.Refresh()
    }

    if (-not $process.HasExited) {
        Stop-Process -Id $process.Id -Force
        Write-Warning "Address universe batch $BatchNumber timed out after $BatchTimeoutMinutes minutes and was stopped."
    }
    $process.Refresh()

    $lines = @()
    if (Test-Path $stdoutPath) {
        $lines += @(Get-Content $stdoutPath)
    }
    if ((Test-Path $stderrPath) -and (Get-Item $stderrPath).Length -gt 0) {
        $lines += @(Get-Content $stderrPath | ForEach-Object { "ERR: $_" })
    }
    if ($process.ExitCode -ne 0) {
        $lines += "EXIT_CODE: $($process.ExitCode)"
    }
    return $lines
}

while ((Get-Date) -lt $deadline -and $batch -lt $MaxBatches) {
    $batch += 1
    Write-Host "Address universe batch $batch of $MaxBatches"

    $lines = Invoke-TileBatch -BatchNumber $batch
    $lines | ForEach-Object { Write-Host $_ }

    $failedLine = @($lines | Where-Object { $_ -match "^EXIT_CODE: [1-9]" } | Select-Object -Last 1)
    if ($failedLine.Count -gt 0) {
        Write-Warning "Address universe batch $batch failed. Stopping this backfill run so the error can be fixed."
        break
    }

    $remainingLine = @($lines | Where-Object { $_ -match "^Tiles remaining:" } | Select-Object -Last 1)
    if ($remainingLine.Count -gt 0) {
        $remaining = [int](($remainingLine[-1] -replace "[^0-9]", ""))
        if ($remaining -le 0) {
            Write-Host "Address universe import complete."
            break
        }
    }
}

if ($RefreshDispatch) {
    & (Join-Path $PSScriptRoot "Run-DispatchRefresh.ps1") `
        -DbPath $DbPath `
        -ExportLimit $ExportLimit
}

Write-Host "Backfill batches attempted: $batch"
Write-Host "Backfill started: $($started.ToString("s"))"
Write-Host "Backfill ended: $((Get-Date).ToString("s"))"
