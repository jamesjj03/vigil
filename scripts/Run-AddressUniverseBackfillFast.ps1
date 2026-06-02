param(
    [string]$DbPath = (Join-Path $PSScriptRoot "..\data\vigil.db"),
    [string]$AddressCsv = (Join-Path $PSScriptRoot "..\data\addresses.csv"),
    [string]$MarketId = "dayton_oh",
    [double]$CenterLat = 39.7589,
    [double]$CenterLon = -84.1916,
    [double]$RadiusMi = 250.0,
    [double]$TileDeg = 0.10,
    [ValidateSet("distance","far","least_attempts","random","random_seeded")]
    [string]$TileOrder = "random_seeded",
    [int]$RandomSeed = 52700,
    [int]$BatchTiles = 100,
    [int]$BatchNewRows = 0,
    [int]$Workers = 8,
    [int]$MaxBatches = 50,
    [double]$MaxHours = 4.0,
    [int]$BatchTimeoutMinutes = 12,
    [int]$RequestTimeoutSec = 120,
    [switch]$ExportCsv,
    [int]$ExportLimit = 0,
    [switch]$ImportExistingCsv,
    [switch]$RefreshDispatch
)

$ErrorActionPreference = "Stop"

$started = Get-Date
$deadline = $started.AddHours($MaxHours)
$batch = 0
$logDir = Join-Path $PSScriptRoot "..\outputs\loop_logs"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null

while ((Get-Date) -lt $deadline -and $batch -lt $MaxBatches) {
    $batch += 1
    $seed = $RandomSeed + $batch
    $stamp = Get-Date -Format "yyyyMMdd-HHmmss"
    $logPath = Join-Path $logDir "$stamp-address-fast-$batch.log"
    Write-Host "Fast address universe batch $batch of $MaxBatches"

    $args = @(
        (Join-Path $PSScriptRoot "..\vigil\import_overture_tiles_parallel.py"),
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
        "--workers", $Workers,
        "--request-timeout", $RequestTimeoutSec
    )
    if ($ExportCsv) {
        $args += @("--export-csv", "--export-limit", $ExportLimit)
    }
    if ($ImportExistingCsv) {
        $args += "--import-existing-csv"
    }

    $stdoutPath = $logPath
    $stderrPath = $logPath -replace "\.log$", ".err.log"
    $process = Start-Process -FilePath "python" -ArgumentList $args -RedirectStandardOutput $stdoutPath -RedirectStandardError $stderrPath -PassThru -WindowStyle Hidden
    $batchDeadline = (Get-Date).AddMinutes($BatchTimeoutMinutes)
    while (-not $process.HasExited -and (Get-Date) -lt $batchDeadline) {
        Start-Sleep -Seconds 5
        $process.Refresh()
    }

    if (-not $process.HasExited) {
        Stop-Process -Id $process.Id -Force
        Write-Warning "Fast address batch $batch timed out after $BatchTimeoutMinutes minutes and was stopped."
    }
    $process.Refresh()

    if (Test-Path $stdoutPath) {
        Get-Content $stdoutPath | ForEach-Object { Write-Host $_ }
    }
    if ((Test-Path $stderrPath) -and (Get-Item $stderrPath).Length -gt 0) {
        Get-Content $stderrPath | ForEach-Object { Write-Warning $_ }
    }
    if ($process.ExitCode -ne 0 -and $process.ExitCode -ne $null) {
        Write-Warning "Fast address batch $batch exited with code $($process.ExitCode). Continuing because import tiles are resumable."
    }

    $remainingLine = @(Get-Content $logPath | Where-Object { $_ -match "^Tiles remaining:" } | Select-Object -Last 1)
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

Write-Host "Fast backfill batches attempted: $batch"
Write-Host "Fast backfill started: $($started.ToString("s"))"
Write-Host "Fast backfill ended: $((Get-Date).ToString("s"))"
