param(
    [string]$DataDir = (Join-Path $PSScriptRoot "..\data"),
    [string]$OutputDir = (Join-Path $PSScriptRoot "..\outputs")
)

$ErrorActionPreference = "Stop"

function To-Number {
    param([string]$Value)
    if ([string]::IsNullOrWhiteSpace($Value)) { return 0.0 }
    return [double]$Value
}

function Safe-Rate {
    param([double]$Numerator, [double]$Denominator)
    if ($Denominator -le 0) { return 0.0 }
    return $Numerator / $Denominator
}

function Escape-Html {
    param([string]$Text)
    return [System.Net.WebUtility]::HtmlEncode($Text)
}

function New-SummaryRow {
    param([string]$GroupType, [string]$GroupName, [array]$Rows, [hashtable]$ScoreByAddress)
    $doors = ($Rows | ForEach-Object { To-Number $_.doors_knocked } | Measure-Object -Sum).Sum
    $contacts = ($Rows | ForEach-Object { To-Number $_.contacts } | Measure-Object -Sum).Sum
    $pitches = ($Rows | ForEach-Object { To-Number $_.pitches } | Measure-Object -Sum).Sum
    $sales = ($Rows | ForEach-Object { To-Number $_.sales } | Measure-Object -Sum).Sum
    $callbacks = ($Rows | ForEach-Object { To-Number $_.callbacks } | Measure-Object -Sum).Sum
    $noAnswer = ($Rows | ForEach-Object { To-Number $_.no_answer } | Measure-Object -Sum).Sum
    $notInterested = ($Rows | ForEach-Object { To-Number $_.not_interested } | Measure-Object -Sum).Sum
    $alreadyHasFiber = ($Rows | ForEach-Object { To-Number $_.already_has_fiber } | Measure-Object -Sum).Sum
    $accessIssues = ($Rows | ForEach-Object { To-Number $_.access_issues } | Measure-Object -Sum).Sum
    $scores = New-Object System.Collections.Generic.List[double]
    foreach ($row in $Rows) {
        if ($row.address_id -and $ScoreByAddress.ContainsKey($row.address_id)) {
            [void]$scores.Add([double]$ScoreByAddress[$row.address_id].score)
        }
    }
    $avgScore = if ($scores.Count -gt 0) { ($scores | Measure-Object -Average).Average } else { 0.0 }
    return [pscustomobject]@{
        group_type = $GroupType
        group_name = $GroupName
        rows = $Rows.Count
        avg_score = "{0:N1}" -f $avgScore
        doors_knocked = [int]$doors
        contacts = [int]$contacts
        pitches = [int]$pitches
        sales = [int]$sales
        callbacks = [int]$callbacks
        no_answer = [int]$noAnswer
        not_interested = [int]$notInterested
        already_has_fiber = [int]$alreadyHasFiber
        access_issues = [int]$accessIssues
        contact_rate = "{0:P1}" -f (Safe-Rate $contacts $doors)
        pitch_rate = "{0:P1}" -f (Safe-Rate $pitches $contacts)
        close_rate = "{0:P1}" -f (Safe-Rate $sales $pitches)
        sales_per_100_doors = "{0:N1}" -f ((Safe-Rate $sales $doors) * 100.0)
        callbacks_per_100_doors = "{0:N1}" -f ((Safe-Rate $callbacks $doors) * 100.0)
        no_answer_rate = "{0:P1}" -f (Safe-Rate $noAnswer $doors)
    }
}

New-Item -ItemType Directory -Force -Path $OutputDir | Out-Null

$outcomesPath = Join-Path $DataDir "rep_outcomes.csv"
$scoresPath = Join-Path $OutputDir "turf_scores.csv"
if (-not (Test-Path $outcomesPath)) { throw "Missing outcomes file: $outcomesPath" }

$outcomes = @(Import-Csv $outcomesPath | Where-Object { $_.address_id -or $_.neighborhood -or $_.experiment_id })
$scores = if (Test-Path $scoresPath) { @(Import-Csv $scoresPath) } else { @() }
$scoreByAddress = @{}
foreach ($score in $scores) {
    if ($score.address_id -and -not $scoreByAddress.ContainsKey($score.address_id)) {
        $scoreByAddress[$score.address_id] = $score
    }
}

$summaryRows = New-Object System.Collections.Generic.List[object]
if ($outcomes.Count -gt 0) {
    foreach ($group in @($outcomes | Group-Object experiment_id)) {
        $name = if ($group.Name) { $group.Name } else { "unassigned" }
        [void]$summaryRows.Add((New-SummaryRow "experiment" $name @($group.Group) $scoreByAddress))
    }
    foreach ($group in @($outcomes | Group-Object neighborhood)) {
        $name = if ($group.Name) { $group.Name } else { "unknown" }
        [void]$summaryRows.Add((New-SummaryRow "neighborhood" $name @($group.Group) $scoreByAddress))
    }
    foreach ($group in @($outcomes | Group-Object knock_window)) {
        $name = if ($group.Name) { $group.Name } else { "unknown" }
        [void]$summaryRows.Add((New-SummaryRow "knock_window" $name @($group.Group) $scoreByAddress))
    }
    foreach ($group in @($outcomes | Group-Object team)) {
        $name = if ($group.Name) { $group.Name } else { "unknown" }
        [void]$summaryRows.Add((New-SummaryRow "team" $name @($group.Group) $scoreByAddress))
    }
}

$summaryPath = Join-Path $OutputDir "field_outcome_summary.csv"
$summaryHeaders = @("group_type","group_name","rows","avg_score","doors_knocked","contacts","pitches","sales","callbacks","no_answer","not_interested","already_has_fiber","access_issues","contact_rate","pitch_rate","close_rate","sales_per_100_doors","callbacks_per_100_doors","no_answer_rate")
if ($summaryRows.Count -gt 0) {
    $summaryRows | Select-Object $summaryHeaders | Export-Csv $summaryPath -NoTypeInformation
} else {
    ($summaryHeaders -join ",") | Set-Content -Path $summaryPath -Encoding UTF8
}

$calibrationRows = New-Object System.Collections.Generic.List[object]
if ($outcomes.Count -gt 0 -and $scores.Count -gt 0) {
    $joined = New-Object System.Collections.Generic.List[object]
    foreach ($row in $outcomes) {
        if (-not $row.address_id -or -not $scoreByAddress.ContainsKey($row.address_id)) { continue }
        $score = $scoreByAddress[$row.address_id]
        [void]$joined.Add([pscustomobject]@{
            score_band = $score.score_band
            score = [double]$score.score
            doors_knocked = $row.doors_knocked
            contacts = $row.contacts
            pitches = $row.pitches
            sales = $row.sales
            callbacks = $row.callbacks
        })
    }
    foreach ($group in @($joined | Group-Object score_band)) {
        $items = @($group.Group)
        $doors = ($items | ForEach-Object { To-Number $_.doors_knocked } | Measure-Object -Sum).Sum
        $sales = ($items | ForEach-Object { To-Number $_.sales } | Measure-Object -Sum).Sum
        $callbacks = ($items | ForEach-Object { To-Number $_.callbacks } | Measure-Object -Sum).Sum
        [void]$calibrationRows.Add([pscustomobject]@{
            score_band = $group.Name
            rows = $items.Count
            avg_score = "{0:N1}" -f (($items | ForEach-Object { $_.score } | Measure-Object -Average).Average)
            doors_knocked = [int]$doors
            sales = [int]$sales
            callbacks = [int]$callbacks
            sales_per_100_doors = "{0:N1}" -f ((Safe-Rate $sales $doors) * 100.0)
            callbacks_per_100_doors = "{0:N1}" -f ((Safe-Rate $callbacks $doors) * 100.0)
        })
    }
}

$calibrationPath = Join-Path $OutputDir "score_calibration.csv"
$calibrationHeaders = @("score_band","rows","avg_score","doors_knocked","sales","callbacks","sales_per_100_doors","callbacks_per_100_doors")
if ($calibrationRows.Count -gt 0) {
    $calibrationRows | Select-Object $calibrationHeaders | Export-Csv $calibrationPath -NoTypeInformation
} else {
    ($calibrationHeaders -join ",") | Set-Content -Path $calibrationPath -Encoding UTF8
}

$tableRows = New-Object System.Collections.Generic.List[string]
foreach ($row in ($summaryRows | Sort-Object {[double]$_.sales_per_100_doors} -Descending | Select-Object -First 100)) {
    $groupType = Escape-Html $row.group_type
    $groupName = Escape-Html $row.group_name
    [void]$tableRows.Add(@"
<tr>
  <td>$groupType</td>
  <td>$groupName</td>
  <td>$($row.avg_score)</td>
  <td>$($row.doors_knocked)</td>
  <td>$($row.contacts)</td>
  <td>$($row.sales)</td>
  <td>$($row.callbacks)</td>
  <td>$($row.contact_rate)</td>
  <td>$($row.close_rate)</td>
  <td>$($row.sales_per_100_doors)</td>
</tr>
"@)
}

$dashboardHtml = @"
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>VIGIL Field Outcomes</title>
  <style>
    body { margin: 0; padding: 24px; background: #0b1110; color: #e8efec; font-family: Arial, Helvetica, sans-serif; }
    h1 { margin: 0 0 6px; font-size: 24px; }
    p { margin: 0 0 18px; color: #91a39d; }
    table { width: 100%; border-collapse: collapse; background: #111a18; }
    th, td { padding: 10px; border-bottom: 1px solid #243532; text-align: left; font-size: 13px; }
    th { color: #9fb2ac; font-size: 12px; text-transform: uppercase; }
  </style>
</head>
<body>
  <h1>VIGIL Field Outcomes</h1>
  <p>Outcome rows: $($outcomes.Count). Summary groups: $($summaryRows.Count).</p>
  <table>
    <thead>
      <tr>
        <th>Group</th>
        <th>Name</th>
        <th>Avg Score</th>
        <th>Doors</th>
        <th>Contacts</th>
        <th>Sales</th>
        <th>Callbacks</th>
        <th>Contact Rate</th>
        <th>Close Rate</th>
        <th>Sales / 100</th>
      </tr>
    </thead>
    <tbody>
      $($tableRows -join "`n")
    </tbody>
  </table>
</body>
</html>
"@

Set-Content -Path (Join-Path $OutputDir "field-dashboard.html") -Value $dashboardHtml -Encoding UTF8

Write-Host "Outcome rows: $($outcomes.Count)"
Write-Host "Outcome summary: $summaryPath"
Write-Host "Score calibration: $calibrationPath"
Write-Host "Field dashboard: $(Join-Path $OutputDir 'field-dashboard.html')"
