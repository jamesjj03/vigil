param(
    [string]$DataDir = (Join-Path $PSScriptRoot "..\data"),
    [string]$OutputDir = (Join-Path $PSScriptRoot "..\outputs"),
    [double]$CenterLat = 39.7589,
    [double]$CenterLon = -84.1916,
    [double]$RadiusMi = 12.0,
    [int]$LookbackDays = 45
)

$ErrorActionPreference = "Stop"

function Parse-DateValue {
    param([string]$Value)
    return [datetime]::Parse($Value)
}

function Get-RecencyMultiplier {
    param([datetime]$Now, [datetime]$ObservedAt)
    $ageDays = [Math]::Max(($Now - $ObservedAt).TotalDays, 0)
    if ($ageDays -le 3) { return 1.30 }
    if ($ageDays -le 10) { return 1.00 }
    if ($ageDays -le 30) { return 0.65 }
    if ($ageDays -le 60) { return 0.35 }
    return 0.15
}

function Get-Strength {
    param([double]$Value)
    return [Math]::Max([Math]::Min($Value, 5), 0) / 5
}

function Get-ScoreBand {
    param([double]$Score)
    if ($Score -ge 75) { return "hot" }
    if ($Score -ge 50) { return "warm" }
    if ($Score -ge 25) { return "watch" }
    return "cold"
}

function Get-Recommendation {
    param([double]$Score, [string]$Status, [string]$EventType)
    if ($EventType -eq "newly_available" -and $Score -ge 60) { return "send_team_now" }
    if ($Status -eq "yes" -and $Score -ge 50) { return "qualify_and_knock" }
    if ($Score -ge 45) { return "pre_knock_or_recheck" }
    if ($Score -ge 25) { return "watch_for_next_signal" }
    return "ignore_for_now"
}

function Escape-Html {
    param([string]$Text)
    return [System.Net.WebUtility]::HtmlEncode($Text)
}

function Add-Reason {
    param([System.Collections.Generic.List[string]]$Reasons, [string]$Reason)
    if ([string]::IsNullOrWhiteSpace($Reason)) { return }
    if (-not $Reasons.Contains($Reason)) {
        [void]$Reasons.Add($Reason)
    }
}

New-Item -ItemType Directory -Force -Path $DataDir, $OutputDir | Out-Null

$addressPath = Join-Path $DataDir "addresses.csv"
$availabilityPath = Join-Path $DataDir "availability_checks.csv"
$signalsPath = Join-Path $DataDir "signals.csv"
$feedbackPath = Join-Path $DataDir "rep_feedback.csv"

foreach ($path in @($addressPath, $availabilityPath, $signalsPath, $feedbackPath)) {
    if (-not (Test-Path $path)) {
        throw "Missing required data file: $path"
    }
}

$now = Get-Date

$addresses = Import-Csv $addressPath | ForEach-Object {
    [pscustomobject]@{
        AddressId = $_.address_id.Trim()
        Address = $_.address.Trim()
        City = $_.city.Trim()
        State = $_.state.Trim()
        Zip = $_.zip.Trim()
        Lat = [double]$_.lat
        Lon = [double]$_.lon
        Neighborhood = if ($_.neighborhood) { $_.neighborhood.Trim() } else { "Unknown" }
        PropertyType = if ($_.property_type) { $_.property_type.Trim().ToLowerInvariant() } else { "unknown" }
        Units = if ($_.units) { [int][double]$_.units } else { 1 }
        BuiltYear = if ($_.built_year) { [int]$_.built_year } else { $null }
        PriorityNotes = $_.priority_notes
    }
}

$availability = Import-Csv $availabilityPath | Where-Object { $_.address_id } | ForEach-Object {
    [pscustomobject]@{
        CheckedAt = Parse-DateValue $_.checked_at
        AddressId = $_.address_id.Trim()
        Provider = if ($_.provider) { $_.provider.Trim() } else { "unknown" }
        Status = if ($_.status) { $_.status.Trim().ToLowerInvariant() } else { "unknown" }
        Source = $_.source
        Notes = $_.notes
    }
} | Sort-Object CheckedAt

$signals = Import-Csv $signalsPath | Where-Object { $_.address_id -or $_.neighborhood } | ForEach-Object {
    [pscustomobject]@{
        ObservedAt = Parse-DateValue $_.observed_at
        AddressId = if ($_.address_id) { $_.address_id.Trim() } else { "" }
        Neighborhood = if ($_.neighborhood) { $_.neighborhood.Trim() } else { "" }
        SignalType = if ($_.signal_type) { $_.signal_type.Trim().ToLowerInvariant() } else { "unknown" }
        Strength = if ($_.strength) { [double]$_.strength } else { 1.0 }
        Source = $_.source
        Description = $_.description
    }
} | Sort-Object ObservedAt

$evidenceSignalsPath = Join-Path $DataDir "evidence_signals.csv"
if ((Test-Path $evidenceSignalsPath) -and (Get-Item $evidenceSignalsPath).Length -gt 0) {
    $evidenceSignals = @(Import-Csv $evidenceSignalsPath | Where-Object { $_.address_id -or $_.neighborhood } | ForEach-Object {
        [pscustomobject]@{
            ObservedAt = Parse-DateValue $_.observed_at
            AddressId = if ($_.address_id) { $_.address_id.Trim() } else { "" }
            Neighborhood = if ($_.neighborhood) { $_.neighborhood.Trim() } else { "" }
            SignalType = if ($_.signal_type) { $_.signal_type.Trim().ToLowerInvariant() } else { "unknown" }
            Strength = if ($_.strength) { [double]$_.strength } else { 1.0 }
            Source = $_.source
            Description = $_.description
        }
    })
    $signals = @($signals) + $evidenceSignals | Sort-Object ObservedAt
}

$fccSignalsPath = Join-Path $DataDir "fcc_signals.csv"
if ((Test-Path $fccSignalsPath) -and (Get-Item $fccSignalsPath).Length -gt 0) {
    $fccSignals = @(Import-Csv $fccSignalsPath | Where-Object { $_.address_id -or $_.neighborhood } | ForEach-Object {
        [pscustomobject]@{
            ObservedAt = Parse-DateValue $_.observed_at
            AddressId = if ($_.address_id) { $_.address_id.Trim() } else { "" }
            Neighborhood = if ($_.neighborhood) { $_.neighborhood.Trim() } else { "" }
            SignalType = if ($_.signal_type) { $_.signal_type.Trim().ToLowerInvariant() } else { "unknown" }
            Strength = if ($_.strength) { [double]$_.strength } else { 1.0 }
            Source = $_.source
            Description = $_.description
        }
    })
    $signals = @($signals) + $fccSignals | Sort-Object ObservedAt
}

$feedback = Import-Csv $feedbackPath | Where-Object { $_.address_id -or $_.neighborhood } | ForEach-Object {
    [pscustomobject]@{
        ObservedAt = Parse-DateValue $_.observed_at
        AddressId = if ($_.address_id) { $_.address_id.Trim() } else { "" }
        Neighborhood = if ($_.neighborhood) { $_.neighborhood.Trim() } else { "" }
        FeedbackType = if ($_.feedback_type) { $_.feedback_type.Trim().ToLowerInvariant() } else { "unknown" }
        Strength = if ($_.strength) { [double]$_.strength } else { 1.0 }
        Rep = $_.rep
        Notes = $_.notes
    }
} | Sort-Object ObservedAt

$events = New-Object System.Collections.Generic.List[object]
$availability | Group-Object { "$($_.AddressId)|$($_.Provider)" } | ForEach-Object {
    $items = @($_.Group | Sort-Object CheckedAt)
    for ($i = 1; $i -lt $items.Count; $i++) {
        $previous = $items[$i - 1]
        $current = $items[$i]
        if ($previous.Status -eq $current.Status) { continue }

        $eventType = "status_change"
        if ($current.Status -eq "yes" -and $previous.Status -ne "yes") {
            $eventType = "newly_available"
        } elseif ($previous.Status -eq "yes" -and $current.Status -ne "yes") {
            $eventType = "lost_availability"
        }

        [void]$events.Add([pscustomobject]@{
            event_at = $current.CheckedAt.ToString("s")
            address_id = $current.AddressId
            provider = $current.Provider
            previous_status = $previous.Status
            current_status = $current.Status
            event_type = $eventType
            days_since_prior = [Math]::Round(($current.CheckedAt - $previous.CheckedAt).TotalDays, 1)
            source = $current.Source
            notes = $current.Notes
            EventAtDate = $current.CheckedAt
        })
    }
}

$latestByAddress = @{}
foreach ($check in $availability) {
    $latestByAddress[$check.AddressId] = $check
}

$eventsByAddress = @{}
foreach ($event in ($events | Sort-Object EventAtDate -Descending)) {
    if (-not $eventsByAddress.ContainsKey($event.address_id)) {
        $eventsByAddress[$event.address_id] = New-Object System.Collections.Generic.List[object]
    }
    [void]$eventsByAddress[$event.address_id].Add($event)
}

$signalWeights = @{
    availability_change = 36.0
    permit = 18.0
    pdf_mention = 14.0
    construction = 16.0
    utility_work = 16.0
    road_closure = 10.0
    pole_attachment = 18.0
    trenching = 18.0
    public_doc = 6.0
    public_works = 8.0
    arcgis_directory = 5.0
    fiber_layer = 20.0
    address_layer = 2.0
    transportation_layer = 4.0
    fcc_fiber_baseline = 10.0
    fcc_broadband_baseline = 5.0
    fiber_provider = 12.0
    broadband = 8.0
    telecom = 8.0
}

$feedbackWeights = @{
    easy_closes = 14.0
    high_interest = 12.0
    callbacks = 10.0
    remote_workers = 8.0
    no_answer = -5.0
    renter_heavy = -6.0
    hoa_issue = -10.0
    already_locked = -12.0
}

$scores = New-Object System.Collections.Generic.List[object]
foreach ($address in $addresses) {
    $score = 0.0
    $signalCount = 0
    $eventType = ""
    $reasons = New-Object System.Collections.Generic.List[string]
    $latest = $null
    $status = "unknown"

    if ($latestByAddress.ContainsKey($address.AddressId)) {
        $latest = $latestByAddress[$address.AddressId]
        $status = $latest.Status
    }

    if ($status -eq "yes") {
        $score += 28.0
        Add-Reason $reasons "fiber currently available"
        if ($latest) {
            $availabilityAgeDays = [Math]::Max(($now - $latest.CheckedAt).TotalDays, 0)
            if ($availabilityAgeDays -le 7) {
                $score += 8.0
                Add-Reason $reasons "fresh availability check"
            } elseif ($availabilityAgeDays -gt 60) {
                $score -= 18.0
                Add-Reason $reasons "availability signal is stale"
            } elseif ($availabilityAgeDays -gt 30) {
                $score -= 12.0
                Add-Reason $reasons "availability older than 30 days"
            } elseif ($availabilityAgeDays -gt 14) {
                $score -= 6.0
                Add-Reason $reasons "availability older than 14 days"
            }
        }
    } elseif ($status -eq "no") {
        $score -= 8.0
        Add-Reason $reasons "latest check says unavailable"
    }

    if ($eventsByAddress.ContainsKey($address.AddressId) -and $eventsByAddress[$address.AddressId].Count -gt 0) {
        $newestEvent = $eventsByAddress[$address.AddressId][0]
        $eventType = $newestEvent.event_type
        if ($newestEvent.event_type -eq "newly_available") {
            $score += $signalWeights.availability_change * (Get-RecencyMultiplier $now $newestEvent.EventAtDate)
            Add-Reason $reasons "availability flipped $($newestEvent.previous_status)->yes"
        } elseif ($newestEvent.event_type -eq "lost_availability") {
            $score -= 25.0
            Add-Reason $reasons "availability recently disappeared"
        }
    }

    if ($address.PropertyType -in @("single_family", "single-family", "sfh")) {
        $score += 5.0
        Add-Reason $reasons "single-family target"
    }
    if ($address.PropertyType -in @("multifamily", "multi_family", "apartment") -and $address.Units -ge 4) {
        $score += 4.0
        Add-Reason $reasons "multi-unit density"
    }
    if ($address.BuiltYear -and $address.BuiltYear -ge 1940 -and $address.BuiltYear -le 2005) {
        $score += 3.0
        Add-Reason $reasons "housing age in normal D2D range"
    }

    $localSignals = @($signals | Where-Object {
        (($now - $_.ObservedAt).TotalDays -le $LookbackDays) -and
        (($_.AddressId -eq $address.AddressId) -or ($_.Neighborhood -and $_.Neighborhood -eq $address.Neighborhood))
    })

    foreach ($signal in $localSignals) {
        $weight = if ($signalWeights.ContainsKey($signal.SignalType)) { $signalWeights[$signal.SignalType] } else { 6.0 }
        $points = $weight * (Get-Strength $signal.Strength) * (Get-RecencyMultiplier $now $signal.ObservedAt)
        $score += $points
        $signalCount += 1
        if ($points -ge 5) {
            Add-Reason $reasons "$($signal.SignalType) signal"
        }
    }

    $localFeedback = @($feedback | Where-Object {
        (($now - $_.ObservedAt).TotalDays -le $LookbackDays) -and
        (($_.AddressId -eq $address.AddressId) -or ($_.Neighborhood -and $_.Neighborhood -eq $address.Neighborhood))
    })

    foreach ($item in $localFeedback) {
        $weight = if ($feedbackWeights.ContainsKey($item.FeedbackType)) { $feedbackWeights[$item.FeedbackType] } else { 4.0 }
        $points = $weight * (Get-Strength $item.Strength) * (Get-RecencyMultiplier $now $item.ObservedAt)
        $score += $points
        $signalCount += 1
        if ([Math]::Abs($points) -ge 4) {
            Add-Reason $reasons "rep feedback: $($item.FeedbackType)"
        }
    }

    $boundedScore = [Math]::Max([Math]::Min($score, 100.0), 0.0)
    $band = Get-ScoreBand $boundedScore
    $recommendation = Get-Recommendation $boundedScore $status $eventType

    [void]$scores.Add([pscustomobject]@{
        generated_at = $now.ToString("s")
        address_id = $address.AddressId
        address = $address.Address
        neighborhood = $address.Neighborhood
        lat = "{0:N6}" -f $address.Lat
        lon = "{0:N6}" -f $address.Lon
        current_status = $status
        event_type = $eventType
        score = "{0:N1}" -f $boundedScore
        score_num = $boundedScore
        score_band = $band
        signal_count = $signalCount
        last_checked_at = if ($latest) { $latest.CheckedAt.ToString("s") } else { "" }
        top_reasons = ($reasons | Select-Object -First 5) -join " | "
        recommended_action = $recommendation
    })
}

$sortedScores = @($scores | Sort-Object score_num -Descending)

$events |
    Select-Object event_at, address_id, provider, previous_status, current_status, event_type, days_since_prior, source, notes |
    Export-Csv (Join-Path $OutputDir "availability_events.csv") -NoTypeInformation

$sortedScores |
    Select-Object generated_at, address_id, address, neighborhood, lat, lon, current_status, event_type, score, score_band, signal_count, last_checked_at, top_reasons, recommended_action |
    Export-Csv (Join-Path $OutputDir "turf_scores.csv") -NoTypeInformation

$neighborhoodRows = $sortedScores | Group-Object neighborhood | ForEach-Object {
    $items = @($_.Group)
    $scoreValues = @($items | ForEach-Object { [double]$_.score_num })
    $reasons = New-Object System.Collections.Generic.List[string]
    foreach ($item in $items | Select-Object -First 5) {
        foreach ($reason in ($item.top_reasons -split " \| ")) {
            Add-Reason $reasons $reason
        }
    }
    [pscustomobject]@{
        generated_at = $now.ToString("s")
        neighborhood = $_.Name
        address_count = $items.Count
        avg_score = "{0:N1}" -f (($scoreValues | Measure-Object -Average).Average)
        max_score = "{0:N1}" -f (($scoreValues | Measure-Object -Maximum).Maximum)
        hot_count = @($items | Where-Object { $_.score_band -eq "hot" }).Count
        watch_count = @($items | Where-Object { $_.score_band -in @("hot", "warm", "watch") }).Count
        top_reasons = ($reasons | Select-Object -First 5) -join " | "
    }
}

$neighborhoodRows |
    Sort-Object {[double]$_.max_score} -Descending |
    Export-Csv (Join-Path $OutputDir "neighborhood_scores.csv") -NoTypeInformation

$colors = @{
    hot = "#ff4d2e"
    warm = "#f7b731"
    watch = "#38a3ff"
    cold = "#758195"
}

$pointMarkup = New-Object System.Collections.Generic.List[string]
$lonScale = 69.0 * [Math]::Max([Math]::Cos($CenterLat * [Math]::PI / 180), 0.1)

foreach ($scoreRow in $sortedScores) {
    $lat = [double]$scoreRow.lat
    $lon = [double]$scoreRow.lon
    $dx = ($lon - $CenterLon) * $lonScale
    $dy = ($lat - $CenterLat) * 69.0
    $distanceRatio = [Math]::Sqrt(($dx * $dx) + ($dy * $dy)) / $RadiusMi
    if ($distanceRatio -gt 1) { continue }
    $x = 50 + ($dx / $RadiusMi) * 48
    $y = 50 - ($dy / $RadiusMi) * 48
    $radius = 1.5 + (($scoreRow.score_num / 100.0) * 2.5)
    $color = $colors[$scoreRow.score_band]
    $title = Escape-Html "$($scoreRow.address) - $($scoreRow.score) - $($scoreRow.recommended_action)"
    $cxText = "{0:N2}" -f $x
    $cyText = "{0:N2}" -f $y
    $radiusText = "{0:N2}" -f $radius
    [void]$pointMarkup.Add("<circle class=""dot"" cx=""$cxText"" cy=""$cyText"" r=""$radiusText"" fill=""$color""><title>$title</title></circle>")
}

$listMarkup = New-Object System.Collections.Generic.List[string]
foreach ($scoreRow in ($sortedScores | Select-Object -First 12)) {
    $color = $colors[$scoreRow.score_band]
    $addressText = Escape-Html $scoreRow.address
    $neighborhoodText = Escape-Html $scoreRow.neighborhood
    $actionText = Escape-Html $scoreRow.recommended_action
    $reasonText = Escape-Html $scoreRow.top_reasons
    [void]$listMarkup.Add(@"
<li>
  <div class="row">
    <div class="addr">$addressText</div>
    <div class="score" style="color:$color">$([Math]::Round($scoreRow.score_num))</div>
  </div>
  <div class="meta">$neighborhoodText &middot; $($scoreRow.current_status) &middot; $actionText</div>
  <div class="meta">$reasonText</div>
</li>
"@)
}

$radarHtml = @"
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>VIGIL Radar</title>
  <style>
    :root { color-scheme: dark; --bg: #09100f; --panel: #101918; --line: #28413c; --text: #e6f1ed; --muted: #8fa29c; --accent: #2de2a7; }
    * { box-sizing: border-box; }
    body { margin: 0; min-height: 100vh; background: radial-gradient(circle at 50% 45%, #10221f 0%, var(--bg) 62%); color: var(--text); font-family: Arial, Helvetica, sans-serif; }
    main { display: grid; grid-template-columns: minmax(320px, 1fr) 420px; gap: 24px; min-height: 100vh; padding: 28px; }
    .radar-wrap { min-height: calc(100vh - 56px); display: grid; place-items: center; }
    .radar { width: min(88vmin, 920px); aspect-ratio: 1; filter: drop-shadow(0 0 24px rgba(45, 226, 167, 0.15)); }
    .ring { fill: none; stroke: var(--line); stroke-width: 0.45; }
    .axis { stroke: #1e3430; stroke-width: 0.35; }
    .sweep { transform-origin: 50px 50px; animation: sweep 7s linear infinite; opacity: 0.85; }
    @keyframes sweep { to { transform: rotate(360deg); } }
    .dot { stroke: rgba(255, 255, 255, 0.8); stroke-width: 0.35; }
    .label { fill: var(--muted); font-size: 2.4px; }
    aside { align-self: center; background: rgba(16, 25, 24, 0.82); border: 1px solid rgba(143, 162, 156, 0.18); border-radius: 8px; padding: 18px; max-height: calc(100vh - 56px); overflow: auto; }
    h1 { margin: 0 0 4px; font-size: 24px; letter-spacing: 0; }
    .sub { margin: 0 0 18px; color: var(--muted); font-size: 13px; }
    .legend { display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; margin-bottom: 18px; }
    .legend span { display: flex; align-items: center; gap: 6px; color: var(--muted); font-size: 12px; text-transform: uppercase; }
    .swatch { width: 9px; height: 9px; border-radius: 50%; display: inline-block; }
    ol { list-style: none; padding: 0; margin: 0; display: grid; gap: 10px; }
    li { border: 1px solid rgba(143, 162, 156, 0.14); border-radius: 8px; padding: 11px; background: rgba(9, 16, 15, 0.52); }
    .row { display: flex; justify-content: space-between; gap: 12px; align-items: baseline; }
    .addr { font-size: 14px; font-weight: 700; }
    .score { font-size: 20px; font-weight: 800; }
    .meta { margin-top: 5px; color: var(--muted); font-size: 12px; line-height: 1.35; }
    @media (max-width: 880px) { main { grid-template-columns: 1fr; padding: 16px; } .radar-wrap { min-height: auto; } aside { max-height: none; } }
  </style>
</head>
<body>
  <main>
    <section class="radar-wrap" aria-label="Radar map">
      <svg class="radar" viewBox="0 0 100 100" role="img" aria-label="VIGIL turf radar">
        <circle cx="50" cy="50" r="48" fill="#07100e" stroke="#2de2a7" stroke-width="0.55"></circle>
        <circle class="ring" cx="50" cy="50" r="12"></circle>
        <circle class="ring" cx="50" cy="50" r="24"></circle>
        <circle class="ring" cx="50" cy="50" r="36"></circle>
        <circle class="ring" cx="50" cy="50" r="48"></circle>
        <line class="axis" x1="2" y1="50" x2="98" y2="50"></line>
        <line class="axis" x1="50" y1="2" x2="50" y2="98"></line>
        <g class="sweep">
          <path d="M50 50 L50 2 A48 48 0 0 1 61.6 3.4 Z" fill="rgba(45,226,167,0.18)"></path>
          <line x1="50" y1="50" x2="50" y2="2" stroke="#2de2a7" stroke-width="0.55"></line>
        </g>
        <text class="label" x="51.5" y="48">center</text>
        $($pointMarkup -join "`n")
      </svg>
    </section>
    <aside>
      <h1>VIGIL Radar</h1>
      <p class="sub">Generated $($now.ToString("s")). Radius: $RadiusMi mi.</p>
      <div class="legend">
        <span><i class="swatch" style="background:$($colors.hot)"></i>Hot</span>
        <span><i class="swatch" style="background:$($colors.warm)"></i>Warm</span>
        <span><i class="swatch" style="background:$($colors.watch)"></i>Watch</span>
        <span><i class="swatch" style="background:$($colors.cold)"></i>Cold</span>
      </div>
      <ol>
        $($listMarkup -join "`n")
      </ol>
    </aside>
  </main>
</body>
</html>
"@

$radarPath = Join-Path $OutputDir "vigil-radar.html"
Set-Content -Path $radarPath -Value $radarHtml -Encoding UTF8

Write-Host "Addresses scored: $($sortedScores.Count)"
Write-Host "Availability events: $($events.Count)"
Write-Host "Neighborhoods scored: $(@($neighborhoodRows).Count)"
Write-Host "Radar: $radarPath"
