param(
    [string]$DataDir = (Join-Path $PSScriptRoot "..\data"),
    [string]$OutputDir = (Join-Path $PSScriptRoot "..\outputs")
)

$ErrorActionPreference = "Stop"

function Read-CsvSafe {
    param([string]$Path)
    if (Test-Path $Path) { return @(Import-Csv $Path) }
    return @()
}

New-Item -ItemType Directory -Force -Path $OutputDir | Out-Null

$addresses = Read-CsvSafe (Join-Path $DataDir "addresses.csv")
$availability = Read-CsvSafe (Join-Path $DataDir "availability_checks.csv")
$marketQuality = Read-CsvSafe (Join-Path $DataDir "market_quality.csv")
$parcels = Read-CsvSafe (Join-Path $DataDir "parcel_assessments.csv")
$leadReadiness = Read-CsvSafe (Join-Path $OutputDir "lead_readiness.csv")
$now = Get-Date

$marketByZip = @{}
foreach ($row in $marketQuality) {
    if ($row.zip) { $marketByZip[$row.zip] = $row }
}

$parcelByAddress = @{}
foreach ($row in $parcels) {
    if ($row.address_id) { $parcelByAddress[$row.address_id] = $row }
}

$latestAvailability = @{}
foreach ($row in ($availability | Sort-Object checked_at)) {
    if ($row.address_id) { $latestAvailability[$row.address_id] = $row }
}

$readinessByAddress = @{}
foreach ($row in $leadReadiness) {
    if ($row.address_id) { $readinessByAddress[$row.address_id] = $row }
}

$rows = New-Object System.Collections.Generic.List[object]
foreach ($group in @($addresses | Where-Object { $_.zip } | Group-Object zip)) {
    $items = @($group.Group)
    $zip = $group.Name
    $withMarket = $marketByZip.ContainsKey($zip)
    $parcelMatched = 0
    $ownerOccupied = 0
    $parcelBlocked = 0
    $availabilityYes = 0
    $availabilityUnknown = 0
    $qualified = 0
    $verifyProperty = 0
    $verifyAvailability = 0
    $blocked = 0

    foreach ($address in $items) {
        if ($parcelByAddress.ContainsKey($address.address_id)) {
            $parcelMatched += 1
            $parcel = $parcelByAddress[$address.address_id]
            if ($parcel.owner_occupied_status -eq "yes") { $ownerOccupied += 1 }
            if ($parcel.suppression_reason -or $parcel.hoa_risk -eq "high") { $parcelBlocked += 1 }
        }

        if ($latestAvailability.ContainsKey($address.address_id)) {
            $status = $latestAvailability[$address.address_id].status
            if ($status -eq "yes") { $availabilityYes += 1 }
            elseif ($status -eq "unknown") { $availabilityUnknown += 1 }
        } else {
            $availabilityUnknown += 1
        }

        if ($readinessByAddress.ContainsKey($address.address_id)) {
            switch ($readinessByAddress[$address.address_id].readiness) {
                "send_now" { $qualified += 1 }
                "verify_property" { $verifyProperty += 1 }
                "verify_availability" { $verifyAvailability += 1 }
                "blocked" { $blocked += 1 }
            }
        }
    }

    $nextNeed = "provider_availability"
    if (-not $withMarket) {
        $nextNeed = "buyer_quality"
    } elseif ($parcelMatched -eq 0) {
        $nextNeed = "parcel_export"
    } elseif ($availabilityYes -eq 0) {
        $nextNeed = "provider_results"
    } elseif ($qualified -eq 0) {
        $nextNeed = "field_feedback_or_filter_review"
    }

    [void]$rows.Add([pscustomobject]@{
        generated_at = $now.ToString("s")
        zip = $zip
        address_count = $items.Count
        has_market_quality = if ($withMarket) { "TRUE" } else { "FALSE" }
        buyer_quality_score = if ($withMarket) { $marketByZip[$zip].buyer_quality_score } else { "" }
        parcel_matched = $parcelMatched
        parcel_match_rate = "{0:N3}" -f ($parcelMatched / [Math]::Max($items.Count, 1))
        owner_occupied_count = $ownerOccupied
        parcel_blocked_count = $parcelBlocked
        availability_yes_count = $availabilityYes
        availability_unknown_count = $availabilityUnknown
        qualified_count = $qualified
        verify_property_count = $verifyProperty
        verify_availability_count = $verifyAvailability
        blocked_count = $blocked
        next_needed_data = $nextNeed
    })
}

$headers = @(
    "generated_at","zip","address_count","has_market_quality","buyer_quality_score",
    "parcel_matched","parcel_match_rate","owner_occupied_count","parcel_blocked_count",
    "availability_yes_count","availability_unknown_count","qualified_count",
    "verify_property_count","verify_availability_count","blocked_count","next_needed_data"
)

$outputPath = Join-Path $OutputDir "qualification_gaps.csv"
$rows |
    Sort-Object `
        @{ Expression = { [int]$_.qualified_count }; Descending = $true }, `
        @{ Expression = { [int]$_.verify_property_count }; Descending = $true }, `
        @{ Expression = { [int]$_.verify_availability_count }; Descending = $true }, `
        @{ Expression = { [int]$_.address_count }; Descending = $true } |
    Select-Object $headers |
    Export-Csv $outputPath -NoTypeInformation

Write-Host "Qualification gap ZIP rows: $($rows.Count)"
Write-Host "Qualification gaps CSV: $outputPath"
