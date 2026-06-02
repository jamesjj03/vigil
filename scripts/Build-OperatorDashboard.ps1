param(
    [string]$OutputDir = (Join-Path $PSScriptRoot "..\outputs")
)

$ErrorActionPreference = "Stop"

function Escape-Html {
    param([string]$Text)
    return [System.Net.WebUtility]::HtmlEncode($Text)
}

function Get-FileCard {
    param([string]$FileName, [string]$Title, [string]$Description)
    $path = Join-Path $OutputDir $FileName
    $exists = Test-Path $path
    $modified = if ($exists) { (Get-Item $path).LastWriteTime.ToString("s") } else { "not generated" }
    $status = if ($exists) { "ready" } else { "missing" }
    $href = Escape-Html $FileName
    $titleText = Escape-Html $Title
    $descText = Escape-Html $Description
    return @"
<a class="card $status" href="$href">
  <strong>$titleText</strong>
  <span>$descText</span>
  <em>$modified</em>
</a>
"@
}

New-Item -ItemType Directory -Force -Path $OutputDir | Out-Null
$now = Get-Date

$cards = @(
    Get-FileCard "vigil-radar.html" "Radar" "Current turf map and ranked address list."
    Get-FileCard "source-dashboard.html" "Sources" "Latest public-source crawl hits and run log."
    Get-FileCard "source-coverage.html" "Source Coverage" "What is pulling, partial, missing, or needs user/export data."
    Get-FileCard "frontier-install-map.html" "Frontier Install Map" "Frontier-first hot zones and first doors to baseline."
    Get-FileCard "frontier-public-signals.html" "Frontier Public Signals" "Municipal notices and public construction evidence for Frontier installs."
    Get-FileCard "evidence-dashboard.html" "Evidence" "Normalized signals with confidence and review flags."
    Get-FileCard "prediction-dashboard.html" "Prediction Queue" "Pre-knock candidates before confirmed availability."
    Get-FileCard "lead-readiness.html" "Lead Readiness" "Qualified send/verify/watch/block decisions with HOA and access blockers."
    Get-FileCard "turf-packages.html" "Turf Packages" "Rep-ready ranked packets by neighborhood."
    Get-FileCard "availability-checker.html" "Availability Checker" "Provider check queue for direct truth."
    Get-FileCard "field-dashboard.html" "Field Outcomes" "Rep results, experiments, and score calibration."
)

$csvRows = New-Object System.Collections.Generic.List[string]
foreach ($file in @(
    "turf_scores.csv",
    "neighborhood_scores.csv",
    "predicted_activation_zones.csv",
    "latest_source_hits.csv",
    "source_coverage.csv",
    "source_coverage_summary.csv",
    "evidence_review_queue.csv",
    "availability_check_queue.csv",
    "lead_readiness.csv",
    "qualified_lead_packages.csv",
    "city_fiber_serviceable.csv",
    "overture_address_import.csv",
    "overture_address_import_runs.csv",
    "address_priority_queue.csv",
    "route_density.csv",
    "rep_probe_batches.csv",
    "provider_check_batches.csv",
    "frontier_public_signal_summary.csv",
    "frontier_public_signals.csv",
    "frontier_install_summary.csv",
    "frontier_install_zones.csv",
    "frontier_zone_doors.csv",
    "field_outcome_summary.csv",
    "score_calibration.csv",
    "arcgis_layers.csv",
    "address_import_candidates.csv"
)) {
    $path = Join-Path $OutputDir $file
    $modified = if (Test-Path $path) { (Get-Item $path).LastWriteTime.ToString("s") } else { "not generated" }
    $href = Escape-Html $file
    [void]$csvRows.Add("<tr><td><a href=""$href"">$href</a></td><td>$modified</td></tr>")
}

$html = @"
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>VIGIL Operator</title>
  <style>
    body { margin: 0; padding: 24px; background: #0b1110; color: #e8efec; font-family: Arial, Helvetica, sans-serif; }
    h1 { margin: 0 0 6px; font-size: 26px; }
    p { margin: 0 0 22px; color: #91a39d; }
    .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 12px; margin-bottom: 28px; }
    .card { display: grid; gap: 8px; padding: 14px; border-radius: 8px; text-decoration: none; color: #e8efec; background: #111a18; border: 1px solid #243532; min-height: 122px; }
    .card:hover { border-color: #3be0aa; }
    .card strong { font-size: 16px; }
    .card span { color: #91a39d; font-size: 13px; line-height: 1.35; }
    .card em { color: #6d817a; font-size: 12px; font-style: normal; align-self: end; }
    .missing { opacity: 0.55; }
    table { width: 100%; border-collapse: collapse; background: #111a18; }
    th, td { padding: 10px; border-bottom: 1px solid #243532; text-align: left; font-size: 13px; }
    th { color: #9fb2ac; font-size: 12px; text-transform: uppercase; }
    a { color: #3be0aa; }
  </style>
</head>
<body>
  <h1>VIGIL Operator</h1>
  <p>Generated $($now.ToString("s")). Use this as the local control surface.</p>
  <div class="grid">
    $($cards -join "`n")
  </div>
  <h2>Data Files</h2>
  <table>
    <thead>
      <tr>
        <th>File</th>
        <th>Updated</th>
      </tr>
    </thead>
    <tbody>
      $($csvRows -join "`n")
    </tbody>
  </table>
</body>
</html>
"@

$dashboardPath = Join-Path $OutputDir "vigil-operator.html"
Set-Content -Path $dashboardPath -Value $html -Encoding UTF8
Write-Host "Operator dashboard: $dashboardPath"
