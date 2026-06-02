param(
    [string]$DataDir = (Join-Path $PSScriptRoot "..\data"),
    [string]$OutputDir = (Join-Path $PSScriptRoot "..\outputs"),
    [int]$LookbackDays = 60,
    [double]$MinPredictionScore = 25
)

$ErrorActionPreference = "Stop"

function Parse-DateValue {
    param([string]$Value)
    return [datetime]::Parse($Value)
}

function Get-RecencyMultiplier {
    param([datetime]$Now, [datetime]$ObservedAt)
    $ageDays = [Math]::Max(($Now - $ObservedAt).TotalDays, 0)
    if ($ageDays -le 7) { return 1.25 }
    if ($ageDays -le 21) { return 1.00 }
    if ($ageDays -le 45) { return 0.65 }
    if ($ageDays -le 90) { return 0.35 }
    return 0.10
}

function Escape-Html {
    param([string]$Text)
    return [System.Net.WebUtility]::HtmlEncode($Text)
}

function Add-Reason {
    param([System.Collections.Generic.List[string]]$Reasons, [string]$Reason)
    if ([string]::IsNullOrWhiteSpace($Reason)) { return }
    if (-not $Reasons.Contains($Reason)) { [void]$Reasons.Add($Reason) }
}

New-Item -ItemType Directory -Force -Path $OutputDir | Out-Null
$addressesPath = Join-Path $DataDir "addresses.csv"
$availabilityPath = Join-Path $DataDir "availability_checks.csv"
$signalsPath = Join-Path $DataDir "signals.csv"
$evidenceSignalsPath = Join-Path $DataDir "evidence_signals.csv"
$fccSignalsPath = Join-Path $DataDir "fcc_signals.csv"

if (-not (Test-Path $addressesPath)) { throw "Missing addresses file: $addressesPath" }

$addresses = @(Import-Csv $addressesPath)
$availability = if (Test-Path $availabilityPath) {
    @(Import-Csv $availabilityPath | Where-Object { $_.address_id } | ForEach-Object {
        [pscustomobject]@{
            CheckedAt = Parse-DateValue $_.checked_at
            AddressId = $_.address_id
            Provider = $_.provider
            Status = if ($_.status) { $_.status.Trim().ToLowerInvariant() } else { "unknown" }
        }
    } | Sort-Object CheckedAt)
} else { @() }

$signals = New-Object System.Collections.Generic.List[object]
foreach ($path in @($signalsPath, $evidenceSignalsPath, $fccSignalsPath)) {
    if ((Test-Path $path) -and (Get-Item $path).Length -gt 0) {
        foreach ($row in @(Import-Csv $path | Where-Object { $_.address_id -or $_.neighborhood })) {
            [void]$signals.Add([pscustomobject]@{
                ObservedAt = Parse-DateValue $row.observed_at
                AddressId = if ($row.address_id) { $row.address_id.Trim() } else { "" }
                Neighborhood = if ($row.neighborhood) { $row.neighborhood.Trim() } else { "" }
                SignalType = if ($row.signal_type) { $row.signal_type.Trim().ToLowerInvariant() } else { "unknown" }
                Strength = if ($row.strength) { [double]$row.strength } else { 1.0 }
                Source = $row.source
                Description = $row.description
            })
        }
    }
}

$latestByAddress = @{}
foreach ($check in $availability) {
    $latestByAddress[$check.AddressId] = $check
}

$predictionWeights = @{
    permit = 14.0
    pdf_mention = 9.0
    public_doc = 6.0
    public_works = 7.0
    construction = 12.0
    utility_work = 13.0
    road_closure = 7.0
    pole_attachment = 16.0
    trenching = 18.0
    fiber = 14.0
    fiber_layer = 16.0
    fiber_provider = 12.0
    broadband = 8.0
    telecom = 9.0
    fcc_fiber_baseline = 5.0
}

$now = Get-Date
$predictionRows = New-Object System.Collections.Generic.List[object]

foreach ($address in $addresses) {
    $latestStatus = "unknown"
    if ($latestByAddress.ContainsKey($address.address_id)) {
        $latestStatus = $latestByAddress[$address.address_id].Status
    }
    if ($latestStatus -eq "yes") { continue }

    $score = 0.0
    $reasons = New-Object System.Collections.Generic.List[string]
    $supportingSignals = 0
    $newestSignalAt = $null

    foreach ($signal in @($signals | Where-Object {
        (($now - $_.ObservedAt).TotalDays -le $LookbackDays) -and
        (($_.AddressId -eq $address.address_id) -or ($_.Neighborhood -and $_.Neighborhood -eq $address.neighborhood))
    })) {
        $weight = if ($predictionWeights.ContainsKey($signal.SignalType)) { $predictionWeights[$signal.SignalType] } else { 3.0 }
        $points = $weight * ([Math]::Min([Math]::Max($signal.Strength, 0), 5) / 5.0) * (Get-RecencyMultiplier $now $signal.ObservedAt)
        $score += $points
        $supportingSignals += 1
        if ($null -eq $newestSignalAt -or $signal.ObservedAt -gt $newestSignalAt) { $newestSignalAt = $signal.ObservedAt }
        if ($points -ge 4) { Add-Reason $reasons "$($signal.SignalType) signal" }
    }

    if ($supportingSignals -ge 3) {
        $score += 8.0
        Add-Reason $reasons "layered signals"
    }
    if ($latestStatus -eq "no") {
        $score += 4.0
        Add-Reason $reasons "currently unavailable but watchable"
    }

    if ($score -lt $MinPredictionScore) { continue }

    $window = "30-60_days"
    if ($score -ge 55) { $window = "0-14_days" }
    elseif ($score -ge 38) { $window = "15-30_days" }

    [void]$predictionRows.Add([pscustomobject]@{
        generated_at = $now.ToString("s")
        address_id = $address.address_id
        address = $address.address
        neighborhood = $address.neighborhood
        lat = $address.lat
        lon = $address.lon
        current_status = $latestStatus
        prediction_score = "{0:N1}" -f ([Math]::Min($score, 100))
        predicted_window = $window
        supporting_signal_count = $supportingSignals
        newest_signal_at = if ($newestSignalAt) { $newestSignalAt.ToString("s") } else { "" }
        reasons = ($reasons | Select-Object -First 5) -join " | "
        recommended_action = if ($window -eq "0-14_days") { "pre_knock_now" } elseif ($window -eq "15-30_days") { "warm_up_area" } else { "watch_and_recheck" }
    })
}

$predictionRows = @($predictionRows | Sort-Object {[double]$_.prediction_score} -Descending)
$predictionPath = Join-Path $OutputDir "predicted_activation_zones.csv"
$predictionHeaders = @("generated_at","address_id","address","neighborhood","lat","lon","current_status","prediction_score","predicted_window","supporting_signal_count","newest_signal_at","reasons","recommended_action")
if ($predictionRows.Count -gt 0) {
    $predictionRows | Select-Object $predictionHeaders | Export-Csv $predictionPath -NoTypeInformation
} else {
    ($predictionHeaders -join ",") | Set-Content -Path $predictionPath -Encoding UTF8
}

$htmlRows = New-Object System.Collections.Generic.List[string]
foreach ($row in ($predictionRows | Select-Object -First 150)) {
    $addr = Escape-Html $row.address
    $area = Escape-Html $row.neighborhood
    $reasons = Escape-Html $row.reasons
    $action = Escape-Html $row.recommended_action
    [void]$htmlRows.Add(@"
<tr>
  <td>$($row.prediction_score)</td>
  <td>$($row.predicted_window)</td>
  <td>$addr</td>
  <td>$area</td>
  <td>$($row.current_status)</td>
  <td>$($row.supporting_signal_count)</td>
  <td>$action</td>
  <td>$reasons</td>
</tr>
"@)
}

$html = @"
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>VIGIL Prediction Queue</title>
  <style>
    body { margin: 0; padding: 24px; background: #0b1110; color: #e8efec; font-family: Arial, Helvetica, sans-serif; }
    h1 { margin: 0 0 6px; font-size: 24px; }
    p { margin: 0 0 18px; color: #91a39d; }
    table { width: 100%; border-collapse: collapse; background: #111a18; }
    th, td { padding: 10px; border-bottom: 1px solid #243532; text-align: left; vertical-align: top; font-size: 13px; }
    th { color: #9fb2ac; font-size: 12px; text-transform: uppercase; }
  </style>
</head>
<body>
  <h1>VIGIL Prediction Queue</h1>
  <p>Generated $($now.ToString("s")). These are not confirmed activations; they are pre-knock/watch candidates.</p>
  <table>
    <thead>
      <tr>
        <th>Prediction</th>
        <th>Window</th>
        <th>Address</th>
        <th>Area</th>
        <th>Status</th>
        <th>Signals</th>
        <th>Action</th>
        <th>Reasons</th>
      </tr>
    </thead>
    <tbody>
      $($htmlRows -join "`n")
    </tbody>
  </table>
</body>
</html>
"@

$htmlPath = Join-Path $OutputDir "prediction-dashboard.html"
Set-Content -Path $htmlPath -Value $html -Encoding UTF8

Write-Host "Predicted activation rows: $($predictionRows.Count)"
Write-Host "Prediction CSV: $predictionPath"
Write-Host "Prediction dashboard: $htmlPath"
