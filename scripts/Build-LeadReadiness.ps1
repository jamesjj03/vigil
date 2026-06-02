param(
    [string]$DataDir = (Join-Path $PSScriptRoot "..\data"),
    [string]$OutputDir = (Join-Path $PSScriptRoot "..\outputs"),
    [double]$SendNowScore = 70,
    [double]$VerifyScore = 45
)

$ErrorActionPreference = "Stop"

function Read-CsvSafe {
    param([string]$Path)
    if (Test-Path $Path) { return @(Import-Csv $Path) }
    return @()
}

function Escape-Html {
    param([string]$Text)
    return [System.Net.WebUtility]::HtmlEncode($Text)
}

function Has-TextMatch {
    param([string]$Text, [string]$Pattern)
    if ([string]::IsNullOrWhiteSpace($Text)) { return $false }
    return $Text -match $Pattern
}

New-Item -ItemType Directory -Force -Path $OutputDir | Out-Null

$scores = Read-CsvSafe (Join-Path $OutputDir "turf_scores.csv")
$addresses = Read-CsvSafe (Join-Path $DataDir "addresses.csv")
$events = Read-CsvSafe (Join-Path $OutputDir "availability_events.csv")
$feedback = Read-CsvSafe (Join-Path $DataDir "rep_feedback.csv")
$evidence = Read-CsvSafe (Join-Path $DataDir "evidence.csv")
$cityFiber = Read-CsvSafe (Join-Path $OutputDir "city_fiber_serviceable.csv")
$marketQuality = Read-CsvSafe (Join-Path $DataDir "market_quality.csv")
$parcelAssessments = Read-CsvSafe (Join-Path $DataDir "parcel_assessments.csv")
$suppressionFlags = Read-CsvSafe (Join-Path $DataDir "suppression_flags.csv")
$now = Get-Date

$addressById = @{}
foreach ($row in $addresses) {
    if ($row.address_id) { $addressById[$row.address_id] = $row }
}

$eventsByAddress = @{}
foreach ($row in $events) {
    if (-not $row.address_id) { continue }
    if (-not $eventsByAddress.ContainsKey($row.address_id)) { $eventsByAddress[$row.address_id] = New-Object System.Collections.Generic.List[object] }
    [void]$eventsByAddress[$row.address_id].Add($row)
}

$feedbackByAddress = @{}
$feedbackByNeighborhood = @{}
foreach ($row in $feedback) {
    if ($row.address_id) {
        if (-not $feedbackByAddress.ContainsKey($row.address_id)) { $feedbackByAddress[$row.address_id] = New-Object System.Collections.Generic.List[object] }
        [void]$feedbackByAddress[$row.address_id].Add($row)
    }
    if ($row.neighborhood) {
        if (-not $feedbackByNeighborhood.ContainsKey($row.neighborhood)) { $feedbackByNeighborhood[$row.neighborhood] = New-Object System.Collections.Generic.List[object] }
        [void]$feedbackByNeighborhood[$row.neighborhood].Add($row)
    }
}

$evidenceByAddress = @{}
$evidenceByNeighborhood = @{}
foreach ($row in $evidence) {
    if ($row.address_id) {
        if (-not $evidenceByAddress.ContainsKey($row.address_id)) { $evidenceByAddress[$row.address_id] = New-Object System.Collections.Generic.List[object] }
        [void]$evidenceByAddress[$row.address_id].Add($row)
    }
    if ($row.neighborhood) {
        if (-not $evidenceByNeighborhood.ContainsKey($row.neighborhood)) { $evidenceByNeighborhood[$row.neighborhood] = New-Object System.Collections.Generic.List[object] }
        [void]$evidenceByNeighborhood[$row.neighborhood].Add($row)
    }
}

$cityFiberById = @{}
foreach ($row in $cityFiber) {
    if ($row.address_id) { $cityFiberById[$row.address_id] = $row }
}

$marketByZip = @{}
foreach ($row in $marketQuality) {
    if ($row.zip) { $marketByZip[$row.zip] = $row }
}

$parcelById = @{}
foreach ($row in $parcelAssessments) {
    if ($row.address_id) { $parcelById[$row.address_id] = $row }
}

$suppressionByAddress = @{}
$suppressionByZip = @{}
$suppressionByNeighborhood = @{}
foreach ($row in $suppressionFlags) {
    if ($row.address_id) {
        if (-not $suppressionByAddress.ContainsKey($row.address_id)) { $suppressionByAddress[$row.address_id] = New-Object System.Collections.Generic.List[object] }
        [void]$suppressionByAddress[$row.address_id].Add($row)
    }
    if ($row.zip) {
        if (-not $suppressionByZip.ContainsKey($row.zip)) { $suppressionByZip[$row.zip] = New-Object System.Collections.Generic.List[object] }
        [void]$suppressionByZip[$row.zip].Add($row)
    }
    if ($row.neighborhood) {
        if (-not $suppressionByNeighborhood.ContainsKey($row.neighborhood)) { $suppressionByNeighborhood[$row.neighborhood] = New-Object System.Collections.Generic.List[object] }
        [void]$suppressionByNeighborhood[$row.neighborhood].Add($row)
    }
}

$blockPattern = "(?i)\b(hoa|home\s*owners?\s*association|condo|minium|gated|private\s+road|no\s+solicit|property\s+manager|security\s+desk|restricted\s+access)\b"
$badFeedback = "^(?i)(hoa_issue|already_locked|renter_heavy|no_soliciting|gated_access|hostile|security_issue)$"
$weakFeedback = "^(?i)(no_answer|renter_heavy|property_manager)$"
$positiveFeedback = "^(?i)(easy_closes|high_interest|callbacks|remote_workers)$"
$blockProperty = "^(?i)(commercial|condo|condominium|apartment|student_housing|industrial|office|retail)$"

$rows = New-Object System.Collections.Generic.List[object]
foreach ($score in $scores) {
    if (-not $score.address_id) { continue }
    $address = if ($addressById.ContainsKey($score.address_id)) { $addressById[$score.address_id] } else { $null }
    $scoreValue = if ($score.score) { [double]$score.score } else { 0.0 }
    $adjustedScore = $scoreValue
    $goReasons = New-Object System.Collections.Generic.List[string]
    $blockers = New-Object System.Collections.Generic.List[string]
    $warnings = New-Object System.Collections.Generic.List[string]

    $currentStatus = if ($score.current_status) { $score.current_status } else { "unknown" }
    if ($currentStatus -eq "yes") { [void]$goReasons.Add("direct availability currently yes") }
    elseif ($currentStatus -eq "unknown") { [void]$warnings.Add("availability unknown") }
    elseif ($currentStatus -eq "no") { [void]$blockers.Add("latest availability says no") }

    $recentFlip = "FALSE"
    if ($eventsByAddress.ContainsKey($score.address_id)) {
        foreach ($event in $eventsByAddress[$score.address_id]) {
            if ($event.event_type -eq "newly_available") {
                $recentFlip = "TRUE"
                [void]$goReasons.Add("recent availability flip")
                break
            }
        }
    }

    $priorityNotes = if ($address) { [string]$address.priority_notes } else { "" }
    $propertyType = if ($address) { [string]$address.property_type } else { "" }
    $zip = if ($address) { [string]$address.zip } else { [string]$score.zip }
    $marketScore = ""
    $ownerOccupiedStatus = "unknown"
    $parcelPropertyType = $propertyType
    $parcelVerified = "FALSE"
    $buyerFitScore = 0.0

    if (Has-TextMatch $priorityNotes "(?i)\b(seed|sample|demo|mock|test)\b") {
        [void]$blockers.Add("sample/seed row - not a real lead")
    }
    if (Has-TextMatch "$priorityNotes $($score.top_reasons)" $blockPattern) {
        [void]$blockers.Add("HOA/access restriction language found")
    }
    if (Has-TextMatch $propertyType $blockProperty) {
        [void]$blockers.Add("property type not clean owner-occupied residential")
    }

    if ($marketByZip.ContainsKey($zip)) {
        $market = $marketByZip[$zip]
        $marketScore = if ($market.buyer_quality_score) { [double]$market.buyer_quality_score } else { 0.0 }
        $buyerFitScore += [double]$marketScore * 0.45
        if ([double]$marketScore -ge 70) {
            $adjustedScore += 10
            [void]$goReasons.Add("strong ZIP buyer-quality score")
        } elseif ([double]$marketScore -ge 55) {
            $adjustedScore += 5
            [void]$goReasons.Add("decent ZIP buyer-quality score")
        } elseif ([double]$marketScore -gt 0 -and [double]$marketScore -lt 35) {
            $adjustedScore -= 6
            [void]$warnings.Add("weak ZIP buyer-quality score")
        }

        if ($market.owner_occupied_rate -and [double]$market.owner_occupied_rate -lt 0.45) {
            $adjustedScore -= 8
            [void]$warnings.Add("ZIP appears renter-heavy")
        }
        if ($market.work_from_home_rate -and [double]$market.work_from_home_rate -ge 0.12) {
            $adjustedScore += 4
            [void]$goReasons.Add("ZIP has remote-worker density")
        }
    } else {
        [void]$warnings.Add("ZIP buyer-quality not imported yet")
    }

    if ($parcelById.ContainsKey($score.address_id)) {
        $parcel = $parcelById[$score.address_id]
        $parcelVerified = if ([double]$parcel.matched_confidence -ge 1.0) { "TRUE" } else { "FALSE" }
        $ownerOccupiedStatus = if ($parcel.owner_occupied_status) { $parcel.owner_occupied_status } else { "unknown" }
        $parcelPropertyType = if ($parcel.property_type) { $parcel.property_type } else { $propertyType }
        if ($parcelVerified -eq "TRUE") {
            $adjustedScore += 6
            $buyerFitScore += 20
            [void]$goReasons.Add("parcel matched to address")
        }
        if ($ownerOccupiedStatus -eq "yes") {
            $adjustedScore += 12
            $buyerFitScore += 25
            [void]$goReasons.Add("parcel suggests owner-occupied")
        } elseif ($ownerOccupiedStatus -eq "no") {
            $adjustedScore -= 18
            [void]$blockers.Add("parcel suggests absentee/rental/non-owner occupant")
        } else {
            [void]$warnings.Add("owner-occupied status unknown")
        }

        if ($parcelPropertyType -match $blockProperty) {
            [void]$blockers.Add("parcel property type is $parcelPropertyType")
        } elseif ($parcelPropertyType -match "^(?i)(single_family|single-family|residential)$") {
            $adjustedScore += 7
            $buyerFitScore += 10
            [void]$goReasons.Add("parcel property type fits D2D residential")
        }

        if ($parcel.hoa_risk -eq "high" -or (Has-TextMatch "$($parcel.land_use) $($parcel.suppression_reason)" $blockPattern)) {
            [void]$blockers.Add("parcel indicates HOA/condo/gated/access risk")
        }
        if ($parcel.suppression_reason) {
            [void]$warnings.Add("parcel suppression note: $($parcel.suppression_reason)")
        }
    } else {
        [void]$warnings.Add("parcel not verified yet")
    }

    $localSuppressions = New-Object System.Collections.Generic.List[object]
    if ($suppressionByAddress.ContainsKey($score.address_id)) {
        foreach ($item in $suppressionByAddress[$score.address_id]) { [void]$localSuppressions.Add($item) }
    }
    if ($zip -and $suppressionByZip.ContainsKey($zip)) {
        foreach ($item in $suppressionByZip[$zip]) { [void]$localSuppressions.Add($item) }
    }
    if ($score.neighborhood -and $suppressionByNeighborhood.ContainsKey($score.neighborhood)) {
        foreach ($item in $suppressionByNeighborhood[$score.neighborhood]) { [void]$localSuppressions.Add($item) }
    }
    foreach ($item in $localSuppressions) {
        if ($item.severity -match "^(?i)(block|high)$") {
            [void]$blockers.Add("suppression: $($item.flag_type) $($item.reason)")
        } else {
            [void]$warnings.Add("suppression watch: $($item.flag_type) $($item.reason)")
        }
    }

    if ($cityFiberById.ContainsKey($score.address_id)) {
        $fiberRow = $cityFiberById[$score.address_id]
        if ($fiberRow.business_flag -eq "TRUE") {
            [void]$blockers.Add("public fiber layer marks this as business/commercial")
        }
        if ($fiberRow.already_customer -match "^(?i)1|true|yes$") {
            [void]$warnings.Add("public fiber layer suggests current internet customer")
        }
        [void]$goReasons.Add("public city fiber serviceable location")
    }

    $localFeedback = New-Object System.Collections.Generic.List[object]
    if ($feedbackByAddress.ContainsKey($score.address_id)) {
        foreach ($item in $feedbackByAddress[$score.address_id]) { [void]$localFeedback.Add($item) }
    }
    if ($score.neighborhood -and $feedbackByNeighborhood.ContainsKey($score.neighborhood)) {
        foreach ($item in $feedbackByNeighborhood[$score.neighborhood]) { [void]$localFeedback.Add($item) }
    }

    $positiveCount = 0
    foreach ($item in $localFeedback) {
        if ($item.feedback_type -match $badFeedback) { [void]$blockers.Add("field feedback: $($item.feedback_type)") }
        elseif ($item.feedback_type -match $weakFeedback) { [void]$warnings.Add("field feedback: $($item.feedback_type)") }
        elseif ($item.feedback_type -match $positiveFeedback) {
            $positiveCount += 1
            [void]$goReasons.Add("field feedback: $($item.feedback_type)")
        }
        if (Has-TextMatch $item.notes $blockPattern) {
            [void]$blockers.Add("field notes mention HOA/access restriction")
        }
    }

    $localEvidence = New-Object System.Collections.Generic.List[object]
    if ($evidenceByAddress.ContainsKey($score.address_id)) {
        foreach ($item in $evidenceByAddress[$score.address_id]) { [void]$localEvidence.Add($item) }
    }
    if ($score.neighborhood -and $evidenceByNeighborhood.ContainsKey($score.neighborhood)) {
        foreach ($item in $evidenceByNeighborhood[$score.neighborhood]) { [void]$localEvidence.Add($item) }
    }
    foreach ($item in $localEvidence) {
        if ($item.signal_type -match "^(?i)(hoa_issue|gated_access|no_soliciting|property_manager|renter_heavy)$") {
            [void]$blockers.Add("evidence signal: $($item.signal_type)")
        }
        if (Has-TextMatch "$($item.title) $($item.snippet)" $blockPattern) {
            [void]$blockers.Add("evidence mentions HOA/access restriction")
        }
    }

    $readiness = "watch"
    $nextAction = "watch_for_next_signal"
    $adjustedScore = [Math]::Min([Math]::Max($adjustedScore, 0.0), 100.0)
    if ($blockers.Count -gt 0) {
        $readiness = "blocked"
        $nextAction = "do_not_send_without_manager_override"
    } elseif ($currentStatus -eq "yes" -and $parcelVerified -eq "TRUE" -and $ownerOccupiedStatus -eq "yes" -and $adjustedScore -ge $SendNowScore) {
        $readiness = "send_now"
        $nextAction = "send_team_now"
    } elseif ($currentStatus -eq "yes" -and $adjustedScore -ge $VerifyScore) {
        $readiness = "verify_property"
        $nextAction = "verify_parcel_owner_occupied_before_dispatch"
    } elseif ($adjustedScore -ge $VerifyScore) {
        $readiness = "verify_availability"
        $nextAction = "run_provider_check_before_dispatch"
    }

    $confidence = 0.35 + ([Math]::Min($adjustedScore, 100.0) / 100.0 * 0.35)
    if ($currentStatus -eq "yes") { $confidence += 0.18 }
    if ($recentFlip -eq "TRUE") { $confidence += 0.08 }
    if ($localEvidence.Count -gt 0) { $confidence += [Math]::Min(0.10, $localEvidence.Count * 0.02) }
    if ($parcelVerified -eq "TRUE") { $confidence += 0.08 }
    if ($ownerOccupiedStatus -eq "yes") { $confidence += 0.06 }
    if ($blockers.Count -gt 0) { $confidence -= 0.25 }
    $confidence = [Math]::Min([Math]::Max($confidence, 0.05), 0.98)

    [void]$rows.Add([pscustomobject]@{
        generated_at = $now.ToString("s")
        lead_id = "lead-$($score.address_id)"
        readiness = $readiness
        next_action = $nextAction
        address_id = $score.address_id
        address = $score.address
        city = if ($address) { $address.city } else { "" }
        state = if ($address) { $address.state } else { "" }
        zip = if ($address) { $address.zip } else { "" }
        neighborhood = $score.neighborhood
        lat = $score.lat
        lon = $score.lon
        score = "{0:N1}" -f $adjustedScore
        base_score = "{0:N1}" -f $scoreValue
        buyer_fit_score = "{0:N1}" -f ([Math]::Min($buyerFitScore, 100.0))
        market_quality_score = if ($marketScore -ne "") { "{0:N1}" -f ([double]$marketScore) } else { "" }
        confidence = "{0:N2}" -f $confidence
        current_status = $currentStatus
        recent_flip = $recentFlip
        property_type = $propertyType
        parcel_property_type = $parcelPropertyType
        parcel_verified = $parcelVerified
        owner_occupied_status = $ownerOccupiedStatus
        source_signal_count = $localEvidence.Count
        positive_feedback_count = $positiveCount
        warning_count = $warnings.Count
        blocker_count = $blockers.Count
        go_reasons = (($goReasons | Select-Object -Unique) -join " | ")
        warnings = (($warnings | Select-Object -Unique) -join " | ")
        blocker_reasons = (($blockers | Select-Object -Unique) -join " | ")
    })
}

$ordered = @($rows | Sort-Object @{ Expression = {
    switch ($_.readiness) {
        "send_now" { 0 }
        "verify_property" { 1 }
        "verify_availability" { 2 }
        "watch" { 3 }
        default { 4 }
    }
}}, @{ Expression = { [double]$_.score }; Descending = $true })

$headers = @("generated_at","lead_id","readiness","next_action","address_id","address","city","state","zip","neighborhood","lat","lon","score","base_score","buyer_fit_score","market_quality_score","confidence","current_status","recent_flip","property_type","parcel_property_type","parcel_verified","owner_occupied_status","source_signal_count","positive_feedback_count","warning_count","blocker_count","go_reasons","warnings","blocker_reasons")
$leadPath = Join-Path $OutputDir "lead_readiness.csv"
if ($ordered.Count -gt 0) {
    $ordered | Select-Object $headers | Export-Csv $leadPath -NoTypeInformation
} else {
    ($headers -join ",") | Set-Content -Path $leadPath -Encoding UTF8
}

$packagePath = Join-Path $OutputDir "qualified_lead_packages.csv"
$packageRows = @($ordered | Where-Object { $_.readiness -eq "send_now" })
if ($packageRows.Count -gt 0) {
    $packageRows | Select-Object $headers | Export-Csv $packagePath -NoTypeInformation
} else {
    ($headers -join ",") | Set-Content -Path $packagePath -Encoding UTF8
}

$tableRows = New-Object System.Collections.Generic.List[string]
foreach ($row in ($ordered | Select-Object -First 300)) {
    $addr = Escape-Html "$($row.address), $($row.city) $($row.zip)"
    $reasons = Escape-Html $row.go_reasons
    $blockers = Escape-Html $row.blocker_reasons
    [void]$tableRows.Add(@"
<tr class="$($row.readiness)">
  <td>$($row.readiness)</td>
  <td>$($row.score)</td>
  <td>$($row.confidence)</td>
  <td>$addr</td>
  <td>$($row.current_status)</td>
  <td>$($row.next_action)</td>
  <td>$reasons</td>
  <td>$blockers</td>
</tr>
"@)
}

$html = @"
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>VIGIL Lead Readiness</title>
  <style>
    body { margin: 0; padding: 24px; background: #0b1110; color: #e8efec; font-family: Arial, Helvetica, sans-serif; }
    h1 { margin: 0 0 6px; font-size: 24px; }
    p { margin: 0 0 18px; color: #91a39d; }
    table { width: 100%; border-collapse: collapse; background: #111a18; }
    th, td { padding: 10px; border-bottom: 1px solid #243532; text-align: left; vertical-align: top; font-size: 13px; }
    th { color: #9fb2ac; font-size: 12px; text-transform: uppercase; }
    tr.send_now td:first-child { color: #3be0aa; font-weight: 700; }
    tr.verify_availability td:first-child { color: #f2c766; font-weight: 700; }
    tr.blocked td:first-child { color: #ff7b7b; font-weight: 700; }
  </style>
</head>
<body>
  <h1>VIGIL Lead Readiness</h1>
  <p>Generated $($now.ToString("s")). Qualified packages: $($packageRows.Count). Blocked rows: $(@($ordered | Where-Object { $_.readiness -eq "blocked" }).Count).</p>
  <table>
    <thead>
      <tr>
        <th>Readiness</th>
        <th>Score</th>
        <th>Confidence</th>
        <th>Address</th>
        <th>Availability</th>
        <th>Next Action</th>
        <th>Reasons</th>
        <th>Blockers</th>
      </tr>
    </thead>
    <tbody>
      $($tableRows -join "`n")
    </tbody>
  </table>
</body>
</html>
"@

Set-Content -Path (Join-Path $OutputDir "lead-readiness.html") -Value $html -Encoding UTF8

Write-Host "Lead readiness rows: $($ordered.Count)"
Write-Host "Qualified lead rows: $($packageRows.Count)"
Write-Host "Lead readiness CSV: $leadPath"
