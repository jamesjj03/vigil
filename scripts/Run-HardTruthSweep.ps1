param(
    [string]$ConfigDir = (Join-Path $PSScriptRoot "..\config"),
    [string]$DataDir = (Join-Path $PSScriptRoot "..\data"),
    [string]$OutputDir = (Join-Path $PSScriptRoot "..\outputs"),
    [string]$DbPath = (Join-Path $PSScriptRoot "..\data\vigil.db"),
    [int]$ParcelMaxRows = 5000,
    [int]$ProviderQueueSize = 100000,
    [int]$ProfileMaxRows = 120000,
    [int]$MaxDocs = 80,
    [switch]$SkipPublicScan,
    [switch]$SkipArcGisParcels,
    [switch]$SkipProviderProbe,
    [switch]$RunLeadReadiness,
    [switch]$ContinueOnError
)

$ErrorActionPreference = "Stop"

function Get-RowCount {
    param([string]$Path)
    if (-not (Test-Path $Path)) { return 0 }
    $item = Get-Item $Path
    if ($item.Length -gt 250MB) { return -1 }
    $reader = $null
    try {
        $reader = [System.IO.File]::OpenText($Path)
        $count = 0
        while ($null -ne $reader.ReadLine()) { $count += 1 }
        return [Math]::Max($count - 1, 0)
    } finally {
        if ($null -ne $reader) { $reader.Dispose() }
    }
}

function Invoke-SweepStep {
    param(
        [string]$Name,
        [scriptblock]$Body
    )
    $started = Get-Date
    Write-Host "==> $Name"
    try {
        & $Body
        $completed = Get-Date
        [pscustomobject]@{
            step = $Name
            status = "ok"
            started_at = $started.ToString("s")
            completed_at = $completed.ToString("s")
            duration_sec = [Math]::Round(($completed - $started).TotalSeconds, 2)
            message = ""
        }
    } catch {
        $completed = Get-Date
        $row = [pscustomobject]@{
            step = $Name
            status = "failed"
            started_at = $started.ToString("s")
            completed_at = $completed.ToString("s")
            duration_sec = [Math]::Round(($completed - $started).TotalSeconds, 2)
            message = $_.Exception.Message
        }
        if (-not $ContinueOnError) { throw }
        Write-Warning "$Name failed: $($_.Exception.Message)"
        $row
    }
}

New-Item -ItemType Directory -Force -Path $OutputDir | Out-Null
$runs = New-Object System.Collections.Generic.List[object]
$runPath = Join-Path $OutputDir "hard_truth_sweep_runs.csv"
$summaryPath = Join-Path $OutputDir "hard_truth_sweep_summary.csv"
$runHeaders = @("step","status","started_at","completed_at","duration_sec","message")
($runHeaders -join ",") | Set-Content -Path $runPath -Encoding UTF8

function Save-SweepRun {
    param([object]$Row)
    if ($Row -is [array]) {
        $Row = @($Row | Where-Object { $_.PSObject.Properties["step"] } | Select-Object -Last 1)[0]
    }
    if ($null -eq $Row) { return }
    $script:runs.Add($Row) | Out-Null
    @($script:runs | ForEach-Object { $_ }) | Export-Csv $script:runPath -NoTypeInformation
}

if (-not $SkipArcGisParcels) {
    Save-SweepRun (Invoke-SweepStep "arcgis_parcels" {
        & (Join-Path $PSScriptRoot "Import-ArcGisParcels.ps1") `
            -OutputCsv (Join-Path $DataDir "parcel_assessments.csv") `
            -SummaryCsv (Join-Path $OutputDir "arcgis_parcel_import_summary.csv") `
            -DbPath $DbPath `
            -MaxRows $ParcelMaxRows `
            -NoDb
    })
}

if (-not $SkipPublicScan) {
    Save-SweepRun (Invoke-SweepStep "public_source_scan" {
        & (Join-Path $PSScriptRoot "Scan-PublicSourcesFast.ps1") `
            -ConfigDir $ConfigDir `
            -DataDir $DataDir `
            -OutputDir $OutputDir `
            -MaxDocs $MaxDocs
    })
    Save-SweepRun (Invoke-SweepStep "evidence_build" {
        & (Join-Path $PSScriptRoot "Build-Evidence.ps1") `
            -ConfigDir $ConfigDir `
            -DataDir $DataDir `
            -OutputDir $OutputDir
    })
}

Save-SweepRun (Invoke-SweepStep "provider_result_import" {
    & (Join-Path $PSScriptRoot "Import-ProviderResults.ps1") `
        -InputPath (Join-Path $DataDir "provider_exports") `
        -AvailabilityCsv (Join-Path $DataDir "availability_checks.csv") `
        -OutputDir $OutputDir `
        -AlsoReadCurrentBatches
})

Save-SweepRun (Invoke-SweepStep "provider_freshness" {
    & (Join-Path $PSScriptRoot "Build-ProviderFreshness.ps1") `
        -DataDir $DataDir `
        -OutputDir $OutputDir `
        -DbPath $DbPath `
        -MaxPerProvider $ProviderQueueSize `
        -MaxCandidates ($ProviderQueueSize * 3) `
        -UseDbAddresses
})

Save-SweepRun (Invoke-SweepStep "provider_check_plan" {
    $args = @{
        OutputDir = $OutputDir
        LimitPerProvider = $ProviderQueueSize
        BatchSize = 250
    }
    if ($SkipProviderProbe) {
        & (Join-Path $PSScriptRoot "Build-ProviderCheckPlan.ps1") @args -SkipProbe
    } else {
        & (Join-Path $PSScriptRoot "Build-ProviderCheckPlan.ps1") @args
    }
})

Save-SweepRun (Invoke-SweepStep "address_profiles" {
    & (Join-Path $PSScriptRoot "Build-UniverseProfiles.ps1") `
        -DataDir $DataDir `
        -OutputDir $OutputDir `
        -DbPath $DbPath `
        -MaxProfiles $ProfileMaxRows
})

Save-SweepRun (Invoke-SweepStep "frontier_public_signals" {
    & (Join-Path $PSScriptRoot "Discover-FrontierPublicSignals.ps1") `
        -ConfigDir $ConfigDir `
        -DataDir $DataDir `
        -OutputDir $OutputDir
})

Save-SweepRun (Invoke-SweepStep "frontier_install_zones" {
    & (Join-Path $PSScriptRoot "Build-FrontierInstallZones.ps1") `
        -OutputDir $OutputDir
})

if ($RunLeadReadiness) {
    Save-SweepRun (Invoke-SweepStep "lead_readiness" {
        & (Join-Path $PSScriptRoot "Build-LeadReadiness.ps1") `
            -DataDir $DataDir `
            -OutputDir $OutputDir
    })
}

Save-SweepRun (Invoke-SweepStep "source_coverage" {
    & (Join-Path $PSScriptRoot "Build-SourceCoverage.ps1") `
        -ConfigDir $ConfigDir `
        -DataDir $DataDir `
        -OutputDir $OutputDir `
        -DbPath $DbPath
})

Save-SweepRun (Invoke-SweepStep "turf_packages" {
    & (Join-Path $PSScriptRoot "Build-TurfPackages.ps1") `
        -OutputDir $OutputDir
})

Save-SweepRun (Invoke-SweepStep "operator_dashboard" {
    & (Join-Path $PSScriptRoot "Build-OperatorDashboard.ps1") `
        -OutputDir $OutputDir
})

$keyFiles = @(
    "arcgis_parcel_import_summary.csv",
    "provider_freshness_summary.csv",
    "frontier_public_signal_summary.csv",
    "frontier_public_signals.csv",
    "frontier_install_summary.csv",
    "frontier_install_zones.csv",
    "frontier_zone_doors.csv",
    "provider_check_summary.csv",
    "universe_profile_summary.csv",
    "nuclear_doors.csv",
    "good_doors.csv",
    "needs_provider_check.csv",
    "blocked_doors.csv",
    "lead_readiness.csv",
    "qualified_lead_packages.csv",
    "source_coverage.csv"
)

$summary = foreach ($file in $keyFiles) {
    $path = Join-Path $OutputDir $file
    [pscustomobject]@{
        generated_at = (Get-Date).ToString("s")
        file = $file
        rows = Get-RowCount $path
        updated_at = if (Test-Path $path) { (Get-Item $path).LastWriteTime.ToString("s") } else { "" }
        bytes = if (Test-Path $path) { (Get-Item $path).Length } else { 0 }
    }
}

$summary | Export-Csv $summaryPath -NoTypeInformation

Write-Host "Hard truth sweep complete."
Write-Host "Run log: $runPath"
Write-Host "Summary: $summaryPath"
