param(
    [string]$ConfigDir = (Join-Path $PSScriptRoot "..\config"),
    [string]$DataDir = (Join-Path $PSScriptRoot "..\data"),
    [string]$OutputDir = (Join-Path $PSScriptRoot "..\outputs"),
    [string]$DbPath = (Join-Path $PSScriptRoot "..\data\vigil.db")
)

$ErrorActionPreference = "Stop"

function Escape-Html {
    param([string]$Text)
    return [System.Net.WebUtility]::HtmlEncode($Text)
}

function Get-RowCount {
    param([string]$Path)
    if (-not (Test-Path $Path)) { return 0 }
    $item = Get-Item $Path
    if ((Split-Path $Path -Leaf) -eq "addresses.csv" -and (Test-Path $DbPath)) {
        try {
            $count = & python -c "import sqlite3,sys; conn=sqlite3.connect(sys.argv[1]); print(conn.execute('select count(*) from addresses').fetchone()[0]); conn.close()" $DbPath
            return [int64]$count
        } catch {
            return 0
        }
    }
    if ($item.Length -gt 250MB) {
        return -1
    }
    $reader = $null
    try {
        $reader = [System.IO.File]::OpenText($Path)
        $lineCount = 0
        while ($null -ne $reader.ReadLine()) {
            $lineCount += 1
        }
        return [Math]::Max($lineCount - 1, 0)
    } catch {
        return 0
    } finally {
        if ($null -ne $reader) {
            $reader.Dispose()
        }
    }
}

function Resolve-ExpectedPath {
    param([string]$FileName, [string]$DataDir, [string]$OutputDir)
    if ([string]::IsNullOrWhiteSpace($FileName)) { return "" }
    $outputPath = Join-Path $OutputDir $FileName
    if (Test-Path $outputPath) { return $outputPath }
    $dataPath = Join-Path $DataDir $FileName
    if (Test-Path $dataPath) { return $dataPath }
    if ($FileName -match "^(addresses|rep_feedback|source_hits|evidence|signals|availability_checks|fcc_broadband_baseline)\.csv$") {
        return $dataPath
    }
    return $outputPath
}

$lanePath = Join-Path $ConfigDir "source_lanes.csv"
if (-not (Test-Path $lanePath)) { throw "Missing source lane config: $lanePath" }

New-Item -ItemType Directory -Force -Path $OutputDir | Out-Null

$now = Get-Date
$rows = New-Object System.Collections.Generic.List[object]
foreach ($lane in @(Import-Csv $lanePath)) {
    $expectedPath = Resolve-ExpectedPath $lane.expected_file $DataDir $OutputDir
    $exists = -not [string]::IsNullOrWhiteSpace($expectedPath) -and (Test-Path $expectedPath)
    $rowCount = if ($exists) { Get-RowCount $expectedPath } else { 0 }
    $updatedAt = if ($exists) { (Get-Item $expectedPath).LastWriteTime.ToString("s") } else { "" }
    $coverage = "missing"

    if ($lane.status -eq "active" -and $rowCount -gt 0) {
        $coverage = "pulling"
    } elseif ($lane.status -eq "active") {
        $coverage = "active_empty"
    } elseif ($lane.status -in @("configured", "partial") -and $rowCount -gt 0) {
        $coverage = "partial_data"
    } elseif ($lane.status -in @("configured", "partial")) {
        $coverage = "configured"
    } elseif ($lane.automation_level -match "manual|operator") {
        $coverage = "needs_user_data"
    }

    [void]$rows.Add([pscustomobject]@{
        generated_at = $now.ToString("s")
        lane_id = $lane.lane_id
        category = $lane.category
        source_name = $lane.source_name
        geography = $lane.geography
        automation_level = $lane.automation_level
        configured_status = $lane.status
        coverage = $coverage
        expected_file = $lane.expected_file
        file_exists = if ($exists) { "TRUE" } else { "FALSE" }
        row_count = $rowCount
        updated_at = $updatedAt
        lead_value = $lane.lead_value
        user_needed = $lane.user_needed
        notes = $lane.notes
    })
}

$headers = @("generated_at","lane_id","category","source_name","geography","automation_level","configured_status","coverage","expected_file","file_exists","row_count","updated_at","lead_value","user_needed","notes")
$csvPath = Join-Path $OutputDir "source_coverage.csv"
if ($rows.Count -gt 0) {
    $rows | Select-Object $headers | Export-Csv $csvPath -NoTypeInformation
} else {
    ($headers -join ",") | Set-Content -Path $csvPath -Encoding UTF8
}

$summaryRows = $rows | Group-Object coverage | ForEach-Object {
    [pscustomobject]@{ coverage = $_.Name; count = $_.Count }
}
$summaryPath = Join-Path $OutputDir "source_coverage_summary.csv"
$summaryRows | Export-Csv $summaryPath -NoTypeInformation

$tableRows = New-Object System.Collections.Generic.List[string]
foreach ($row in ($rows | Sort-Object category, source_name)) {
    $coverage = Escape-Html $row.coverage
    $source = Escape-Html $row.source_name
    $category = Escape-Html $row.category
    $level = Escape-Html $row.automation_level
    $file = Escape-Html $row.expected_file
    $user = Escape-Html $row.user_needed
    $notes = Escape-Html $row.notes
    [void]$tableRows.Add(@"
<tr class="$coverage">
  <td>$coverage</td>
  <td>$category</td>
  <td>$source</td>
  <td>$level</td>
  <td>$($row.row_count)</td>
  <td>$file</td>
  <td>$user</td>
  <td>$notes</td>
</tr>
"@)
}

$html = @"
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>VIGIL Source Coverage</title>
  <style>
    body { margin: 0; padding: 24px; background: #0b1110; color: #e8efec; font-family: Arial, Helvetica, sans-serif; }
    h1 { margin: 0 0 6px; font-size: 24px; }
    p { margin: 0 0 18px; color: #91a39d; }
    table { width: 100%; border-collapse: collapse; background: #111a18; }
    th, td { padding: 10px; border-bottom: 1px solid #243532; text-align: left; vertical-align: top; font-size: 13px; }
    th { color: #9fb2ac; font-size: 12px; text-transform: uppercase; }
    tr.pulling td:first-child { color: #3be0aa; font-weight: 700; }
    tr.partial_data td:first-child, tr.configured td:first-child { color: #f2c766; font-weight: 700; }
    tr.needs_user_data td:first-child, tr.missing td:first-child { color: #ff7b7b; font-weight: 700; }
    tr.active_empty td:first-child { color: #8fb0ff; font-weight: 700; }
  </style>
</head>
<body>
  <h1>VIGIL Source Coverage</h1>
  <p>Generated $($now.ToString("s")). Pulling: $(@($rows | Where-Object { $_.coverage -eq "pulling" }).Count). Needs user/export: $(@($rows | Where-Object { $_.coverage -eq "needs_user_data" }).Count). Configured/partial: $(@($rows | Where-Object { $_.coverage -in @("configured","partial_data","active_empty") }).Count).</p>
  <table>
    <thead>
      <tr>
        <th>Coverage</th>
        <th>Category</th>
        <th>Source</th>
        <th>Automation</th>
        <th>Rows</th>
        <th>File</th>
        <th>User Needed</th>
        <th>Notes</th>
      </tr>
    </thead>
    <tbody>
      $($tableRows -join "`n")
    </tbody>
  </table>
</body>
</html>
"@

Set-Content -Path (Join-Path $OutputDir "source-coverage.html") -Value $html -Encoding UTF8

Write-Host "Source lanes: $($rows.Count)"
Write-Host "Pulling lanes: $(@($rows | Where-Object { $_.coverage -eq "pulling" }).Count)"
Write-Host "Needs user/export lanes: $(@($rows | Where-Object { $_.coverage -eq "needs_user_data" }).Count)"
Write-Host "Source coverage CSV: $csvPath"
