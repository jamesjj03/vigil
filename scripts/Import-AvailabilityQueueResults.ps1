param(
    [string]$DataDir = (Join-Path $PSScriptRoot "..\data"),
    [string]$OutputDir = (Join-Path $PSScriptRoot "..\outputs"),
    [string]$QueuePath = (Join-Path $PSScriptRoot "..\outputs\availability_check_queue.csv")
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

if (-not (Test-Path $QueuePath)) { throw "Missing queue file: $QueuePath" }
New-Item -ItemType Directory -Force -Path $DataDir, $OutputDir | Out-Null

$availabilityPath = Join-Path $DataDir "availability_checks.csv"
if (-not (Test-Path $availabilityPath)) {
    "checked_at,address_id,provider,status,source,notes" | Set-Content -Path $availabilityPath -Encoding UTF8
}

$importLogPath = Join-Path $DataDir "availability_imports.csv"
if (-not (Test-Path $importLogPath)) {
    "imported_at,content_hash,address_id,provider,status,notes" | Set-Content -Path $importLogPath -Encoding UTF8
}

$known = @{}
Import-Csv $importLogPath | ForEach-Object {
    if ($_.content_hash) { $known[$_.content_hash] = $true }
}

$now = Get-Date
$newRows = New-Object System.Collections.Generic.List[object]
$newLogRows = New-Object System.Collections.Generic.List[object]

foreach ($row in @(Import-Csv $QueuePath)) {
    if (-not $row.result_status) { continue }
    $status = $row.result_status.Trim().ToLowerInvariant()
    if ($status -notin @("yes", "no", "unknown")) { continue }
    $notes = if ($row.result_notes) { $row.result_notes.Trim() } else { "" }
    $hashInput = "$($row.generated_at)|$($row.address_id)|$($row.provider)|$status|$notes"
    $hash = Get-ContentHash $hashInput
    if ($known.ContainsKey($hash)) { continue }
    $known[$hash] = $true

    [void]$newRows.Add([pscustomobject]@{
        checked_at = $now.ToString("s")
        address_id = $row.address_id
        provider = $row.provider
        status = $status
        source = "availability_queue"
        notes = $notes
    })

    [void]$newLogRows.Add([pscustomobject]@{
        imported_at = $now.ToString("s")
        content_hash = $hash
        address_id = $row.address_id
        provider = $row.provider
        status = $status
        notes = $notes
    })
}

if ($newRows.Count -gt 0) {
    $allAvailability = New-Object System.Collections.Generic.List[object]
    foreach ($row in @(Import-Csv $availabilityPath)) {
        [void]$allAvailability.Add($row)
    }
    foreach ($row in $newRows) {
        [void]$allAvailability.Add($row)
    }
    $allAvailability | Export-Csv $availabilityPath -NoTypeInformation

    $allLogs = New-Object System.Collections.Generic.List[object]
    foreach ($row in @(Import-Csv $importLogPath)) {
        [void]$allLogs.Add($row)
    }
    foreach ($row in $newLogRows) {
        [void]$allLogs.Add($row)
    }
    $allLogs | Export-Csv $importLogPath -NoTypeInformation
}

Write-Host "Imported availability results: $($newRows.Count)"
Write-Host "Availability file: $availabilityPath"
