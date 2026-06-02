param(
    [string]$OutputDir = (Join-Path $PSScriptRoot "..\outputs"),
    [double]$MinScore = 35,
    [int]$PackageSize = 25
)

$ErrorActionPreference = "Stop"

function Escape-Html {
    param([string]$Text)
    return [System.Net.WebUtility]::HtmlEncode($Text)
}

New-Item -ItemType Directory -Force -Path $OutputDir | Out-Null
$scoresPath = Join-Path $OutputDir "turf_scores.csv"
if (-not (Test-Path $scoresPath)) { throw "Missing turf scores: $scoresPath" }

$scores = @(
    Import-Csv $scoresPath |
        Where-Object {
            [double]$_.score -ge $MinScore -and
            $_.address_id -notmatch "(?i)\b(seed|sample|demo|mock|test)\b|^dtn-" -and
            $_.address -notmatch "(?i)\b(seed|sample|demo|mock|test)\b" -and
            $_.lat -and $_.lon -and
            [Math]::Abs([double]$_.lat) -gt 0.0001 -and
            [Math]::Abs([double]$_.lon) -gt 0.0001
        } |
        Sort-Object neighborhood, {[double]$_.score} -Descending
)
$packageRows = New-Object System.Collections.Generic.List[object]
$now = Get-Date

foreach ($group in @($scores | Group-Object neighborhood)) {
    $neighborhood = if ($group.Name) { $group.Name } else { "Unknown" }
    $items = @($group.Group | Sort-Object {[double]$_.score} -Descending)
    $chunk = 1
    for ($i = 0; $i -lt $items.Count; $i += $PackageSize) {
        $packageId = "$(($neighborhood -replace '[^A-Za-z0-9]+','-').Trim('-').ToLowerInvariant())-$chunk"
        $rank = 1
        foreach ($item in ($items | Select-Object -Skip $i -First $PackageSize)) {
            [void]$packageRows.Add([pscustomobject]@{
                generated_at = $now.ToString("s")
                package_id = $packageId
                neighborhood = $neighborhood
                rank = $rank
                address_id = $item.address_id
                address = $item.address
                lat = $item.lat
                lon = $item.lon
                score = $item.score
                score_band = $item.score_band
                current_status = $item.current_status
                recommended_action = $item.recommended_action
                reasons = $item.top_reasons
            })
            $rank += 1
        }
        $chunk += 1
    }
}

$packagesPath = Join-Path $OutputDir "turf_packages.csv"
$packageHeaders = @("generated_at","package_id","neighborhood","rank","address_id","address","lat","lon","score","score_band","current_status","recommended_action","reasons")
if ($packageRows.Count -gt 0) {
    $packageRows | Select-Object $packageHeaders | Export-Csv $packagesPath -NoTypeInformation
} else {
    ($packageHeaders -join ",") | Set-Content -Path $packagesPath -Encoding UTF8
}

$packageHtml = New-Object System.Collections.Generic.List[string]
foreach ($group in @($packageRows | Group-Object package_id)) {
    $first = @($group.Group)[0]
    $rows = New-Object System.Collections.Generic.List[string]
    foreach ($row in @($group.Group | Sort-Object {[int]$_.rank})) {
        $addr = Escape-Html $row.address
        $reasons = Escape-Html $row.reasons
        $action = Escape-Html $row.recommended_action
        [void]$rows.Add(@"
<tr>
  <td>$($row.rank)</td>
  <td>$addr</td>
  <td>$($row.score)</td>
  <td>$($row.current_status)</td>
  <td>$action</td>
  <td>$reasons</td>
</tr>
"@)
    }
    $neighborhood = Escape-Html $first.neighborhood
    [void]$packageHtml.Add(@"
<section>
  <h2>$($group.Name) <span>$neighborhood</span></h2>
  <table>
    <thead>
      <tr>
        <th>Rank</th>
        <th>Address</th>
        <th>Score</th>
        <th>Status</th>
        <th>Action</th>
        <th>Reasons</th>
      </tr>
    </thead>
    <tbody>
      $($rows -join "`n")
    </tbody>
  </table>
</section>
"@)
}

$html = @"
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>VIGIL Turf Packages</title>
  <style>
    body { margin: 0; padding: 24px; background: #0b1110; color: #e8efec; font-family: Arial, Helvetica, sans-serif; }
    h1 { margin: 0 0 6px; font-size: 24px; }
    p { margin: 0 0 18px; color: #91a39d; }
    section { margin: 24px 0 34px; }
    h2 { font-size: 18px; margin: 0 0 10px; }
    h2 span { color: #91a39d; font-size: 13px; font-weight: 400; }
    table { width: 100%; border-collapse: collapse; background: #111a18; }
    th, td { padding: 10px; border-bottom: 1px solid #243532; text-align: left; vertical-align: top; font-size: 13px; }
    th { color: #9fb2ac; font-size: 12px; text-transform: uppercase; }
  </style>
</head>
<body>
  <h1>VIGIL Turf Packages</h1>
  <p>Generated $($now.ToString("s")). Minimum score: $MinScore. Package size: $PackageSize.</p>
  $($packageHtml -join "`n")
</body>
</html>
"@

$htmlPath = Join-Path $OutputDir "turf-packages.html"
Set-Content -Path $htmlPath -Value $html -Encoding UTF8

Write-Host "Turf package rows: $($packageRows.Count)"
Write-Host "Turf package CSV: $packagesPath"
Write-Host "Turf package HTML: $htmlPath"
