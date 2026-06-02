param(
    [string]$ConfigDir = (Join-Path $PSScriptRoot "..\config"),
    [string]$DataDir = (Join-Path $PSScriptRoot "..\data"),
    [string]$OutputDir = (Join-Path $PSScriptRoot "..\outputs"),
    [double]$MaxAddressMatchMiles = 0.25
)

$ErrorActionPreference = "Stop"

function Get-ContentHash {
    param([string]$Value)
    $bytes = [System.Text.Encoding]::UTF8.GetBytes($Value)
    $sha = [System.Security.Cryptography.SHA256]::Create()
    try {
        return (($sha.ComputeHash($bytes) | ForEach-Object { $_.ToString("x2") }) -join "")
    } finally {
        $sha.Dispose()
    }
}

function Escape-Html {
    param([string]$Text)
    return [System.Net.WebUtility]::HtmlEncode($Text)
}

function Get-Miles {
    param([double]$Lat1, [double]$Lon1, [double]$Lat2, [double]$Lon2)
    $latMiles = ($Lat1 - $Lat2) * 69.0
    $lonMiles = ($Lon1 - $Lon2) * 69.0 * [Math]::Max([Math]::Cos($Lat1 * [Math]::PI / 180.0), 0.1)
    return [Math]::Sqrt(($latMiles * $latMiles) + ($lonMiles * $lonMiles))
}

function Get-NearestAddress {
    param([double]$Lat, [double]$Lon, [array]$Addresses, [double]$MaxMiles)
    $best = $null
    $bestDistance = 999999.0
    foreach ($address in $Addresses) {
        if ([string]::IsNullOrWhiteSpace($address.lat) -or [string]::IsNullOrWhiteSpace($address.lon)) { continue }
        $distance = Get-Miles $Lat $Lon ([double]$address.lat) ([double]$address.lon)
        if ($distance -lt $bestDistance) {
            $bestDistance = $distance
            $best = $address
        }
    }
    if ($best -and $bestDistance -le $MaxMiles) {
        return @{ address = $best; distance = $bestDistance }
    }
    return $null
}

function Get-Reliability {
    param([string]$SourceId, [hashtable]$ReliabilityBySource)
    if ($ReliabilityBySource.ContainsKey($SourceId)) {
        return [double]$ReliabilityBySource[$SourceId].reliability
    }
    return 0.50
}

function Get-DefaultConfidence {
    param([string]$SourceId, [hashtable]$ReliabilityBySource)
    if ($ReliabilityBySource.ContainsKey($SourceId)) {
        return [double]$ReliabilityBySource[$SourceId].default_confidence
    }
    return 0.45
}

function Get-Confidence {
    param(
        [double]$Reliability,
        [double]$DefaultConfidence,
        [double]$Strength,
        [string]$AddressId,
        [string]$Neighborhood,
        [string]$Lat,
        [string]$Lon
    )
    $confidence = ($DefaultConfidence * 0.55) + ($Reliability * 0.30) + (($Strength / 5.0) * 0.15)
    if (-not [string]::IsNullOrWhiteSpace($AddressId)) { $confidence += 0.16 }
    if (-not [string]::IsNullOrWhiteSpace($Neighborhood)) { $confidence += 0.08 }
    if (-not [string]::IsNullOrWhiteSpace($Lat) -and -not [string]::IsNullOrWhiteSpace($Lon)) { $confidence += 0.08 }
    return [Math]::Min([Math]::Max($confidence, 0.05), 0.98)
}

$sourceHitsPath = Join-Path $DataDir "source_hits.csv"
$addressesPath = Join-Path $DataDir "addresses.csv"
$reliabilityPath = Join-Path $ConfigDir "source_reliability.csv"

if (-not (Test-Path $sourceHitsPath)) { throw "Missing source hits file: $sourceHitsPath" }
if (-not (Test-Path $addressesPath)) { throw "Missing addresses file: $addressesPath" }
if (-not (Test-Path $reliabilityPath)) { throw "Missing source reliability config: $reliabilityPath" }

New-Item -ItemType Directory -Force -Path $DataDir, $OutputDir | Out-Null

$addressFile = Get-Item $addressesPath
if ($addressFile.Length -gt 250MB) {
    Write-Host "Address CSV is large; skipping PowerShell nearest-address evidence matching for this run."
    $addresses = @()
} else {
    $addresses = @(Import-Csv $addressesPath)
}
$reliabilityBySource = @{}
Import-Csv $reliabilityPath | ForEach-Object {
    if ($_.source_id) { $reliabilityBySource[$_.source_id] = $_ }
}

$evidenceRows = New-Object System.Collections.Generic.List[object]
$signalRows = New-Object System.Collections.Generic.List[object]

foreach ($hit in @(Import-Csv $sourceHitsPath)) {
    if (-not $hit.source_id -or -not $hit.content_hash) { continue }

    $addressId = ""
    $neighborhood = if ($hit.neighborhood) { $hit.neighborhood } else { "" }
    $lat = if ($hit.lat) { $hit.lat } else { "" }
    $lon = if ($hit.lon) { $hit.lon } else { "" }

    if ($lat -and $lon) {
        $nearest = Get-NearestAddress ([double]$lat) ([double]$lon) $addresses $MaxAddressMatchMiles
        if ($nearest) {
            $addressId = $nearest.address.address_id
            if ([string]::IsNullOrWhiteSpace($neighborhood)) {
                $neighborhood = $nearest.address.neighborhood
            }
        }
    }

    $strength = if ($hit.strength) { [double]$hit.strength } else { 1.0 }
    $reliability = Get-Reliability $hit.source_id $reliabilityBySource
    $defaultConfidence = Get-DefaultConfidence $hit.source_id $reliabilityBySource
    $confidence = Get-Confidence $reliability $defaultConfidence $strength $addressId $neighborhood $lat $lon
    $needsReview = ($confidence -lt 0.55 -or ([string]::IsNullOrWhiteSpace($addressId) -and [string]::IsNullOrWhiteSpace($neighborhood)))
    $evidenceId = "ev-$((Get-ContentHash "$($hit.source_id)|$($hit.content_hash)|$($hit.signal_type)").Substring(0, 14))"

    [void]$evidenceRows.Add([pscustomobject]@{
        evidence_id = $evidenceId
        observed_at = $hit.observed_at
        evidence_type = "public_source"
        source_id = $hit.source_id
        source_name = $hit.source_name
        url = $hit.url
        content_hash = $hit.content_hash
        signal_type = $hit.signal_type
        strength = "{0:N2}" -f $strength
        confidence = "{0:N2}" -f $confidence
        reliability = "{0:N2}" -f $reliability
        address_id = $addressId
        neighborhood = $neighborhood
        lat = $lat
        lon = $lon
        title = $hit.title
        snippet = $hit.snippet
        status = if ($hit.status) { $hit.status } else { "new" }
        needs_review = if ($needsReview) { "TRUE" } else { "FALSE" }
    })

    $adjustedStrength = [Math]::Min(5.0, [Math]::Max(0.5, $strength * (0.55 + ($confidence * 0.45))))
    [void]$signalRows.Add([pscustomobject]@{
        observed_at = $hit.observed_at
        address_id = $addressId
        neighborhood = $neighborhood
        signal_type = $hit.signal_type
        strength = "{0:N2}" -f $adjustedStrength
        source = "$($hit.source_id): $($hit.url)"
        description = "confidence=$('{0:N2}' -f $confidence); $($hit.keyword): $($hit.snippet)"
    })
}

$evidencePath = Join-Path $DataDir "evidence.csv"
$signalsPath = Join-Path $DataDir "evidence_signals.csv"
$evidenceHeaders = @("evidence_id","observed_at","evidence_type","source_id","source_name","url","content_hash","signal_type","strength","confidence","reliability","address_id","neighborhood","lat","lon","title","snippet","status","needs_review")
$signalHeaders = @("observed_at","address_id","neighborhood","signal_type","strength","source","description")
if ($evidenceRows.Count -gt 0) {
    $evidenceRows | Select-Object $evidenceHeaders | Export-Csv $evidencePath -NoTypeInformation
} else {
    ($evidenceHeaders -join ",") | Set-Content -Path $evidencePath -Encoding UTF8
}
if ($signalRows.Count -gt 0) {
    $signalRows | Select-Object $signalHeaders | Export-Csv $signalsPath -NoTypeInformation
} else {
    ($signalHeaders -join ",") | Set-Content -Path $signalsPath -Encoding UTF8
}

$reviewPath = Join-Path $OutputDir "evidence_review_queue.csv"
$reviewRows = @($evidenceRows | Where-Object { $_.needs_review -eq "TRUE" })
if ($reviewRows.Count -gt 0) {
    $reviewRows | Select-Object $evidenceHeaders | Export-Csv $reviewPath -NoTypeInformation
} else {
    ($evidenceHeaders -join ",") | Set-Content -Path $reviewPath -Encoding UTF8
}

$dashboardRows = New-Object System.Collections.Generic.List[string]
foreach ($row in ($evidenceRows | Sort-Object {[double]$_.confidence} -Descending | Select-Object -First 250)) {
    $source = Escape-Html $row.source_name
    $signal = Escape-Html $row.signal_type
    $area = Escape-Html $(if ($row.address_id) { $row.address_id } elseif ($row.neighborhood) { $row.neighborhood } else { "unmapped" })
    $title = Escape-Html $row.title
    $snippet = Escape-Html $row.snippet
    $url = Escape-Html $row.url
    [void]$dashboardRows.Add(@"
<tr>
  <td>$($row.confidence)</td>
  <td>$($row.reliability)</td>
  <td>$signal</td>
  <td>$area</td>
  <td>$source</td>
  <td><a href="$url" target="_blank" rel="noreferrer">$title</a><div>$snippet</div></td>
  <td>$($row.needs_review)</td>
</tr>
"@)
}

$dashboardHtml = @"
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>VIGIL Evidence Dashboard</title>
  <style>
    body { margin: 0; padding: 24px; background: #0b1110; color: #e8efec; font-family: Arial, Helvetica, sans-serif; }
    h1 { margin: 0 0 6px; font-size: 24px; }
    p { margin: 0 0 18px; color: #91a39d; }
    table { width: 100%; border-collapse: collapse; background: #111a18; }
    th, td { padding: 10px; border-bottom: 1px solid #243532; text-align: left; vertical-align: top; font-size: 13px; }
    th { color: #9fb2ac; font-size: 12px; text-transform: uppercase; }
    a { color: #3be0aa; }
    td div { color: #91a39d; margin-top: 4px; line-height: 1.35; }
  </style>
</head>
<body>
  <h1>VIGIL Evidence Dashboard</h1>
  <p>Evidence rows: $($evidenceRows.Count). Review queue: $(@($evidenceRows | Where-Object { $_.needs_review -eq "TRUE" }).Count).</p>
  <table>
    <thead>
      <tr>
        <th>Confidence</th>
        <th>Reliability</th>
        <th>Signal</th>
        <th>Area</th>
        <th>Source</th>
        <th>Evidence</th>
        <th>Review</th>
      </tr>
    </thead>
    <tbody>
      $($dashboardRows -join "`n")
    </tbody>
  </table>
</body>
</html>
"@

Set-Content -Path (Join-Path $OutputDir "evidence-dashboard.html") -Value $dashboardHtml -Encoding UTF8

Write-Host "Evidence rows: $($evidenceRows.Count)"
Write-Host "Evidence signals: $($signalRows.Count)"
Write-Host "Review queue: $reviewPath"
Write-Host "Evidence dashboard: $(Join-Path $OutputDir 'evidence-dashboard.html')"
