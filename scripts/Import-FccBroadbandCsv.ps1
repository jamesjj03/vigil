param(
    [Parameter(Mandatory = $true)]
    [string]$CsvPath,
    [string]$DataDir = (Join-Path $PSScriptRoot "..\data"),
    [string]$OutputDir = (Join-Path $PSScriptRoot "..\outputs"),
    [double]$MaxAddressMatchMiles = 0.10,
    [switch]$AppendAvailability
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

function Get-Field {
    param([object]$Row, [array]$Candidates)
    foreach ($candidate in $Candidates) {
        foreach ($prop in $Row.PSObject.Properties) {
            if ($prop.Name -ieq $candidate -and -not [string]::IsNullOrWhiteSpace([string]$prop.Value)) {
                return ([string]$prop.Value).Trim()
            }
        }
    }
    return ""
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
    if ($best -and $bestDistance -le $MaxMiles) { return $best }
    return $null
}

if (-not (Test-Path $CsvPath)) { throw "Missing FCC CSV: $CsvPath" }
New-Item -ItemType Directory -Force -Path $DataDir, $OutputDir | Out-Null

$addressesPath = Join-Path $DataDir "addresses.csv"
$addresses = if (Test-Path $addressesPath) { @(Import-Csv $addressesPath) } else { @() }
$now = Get-Date
$sourceName = [System.IO.Path]::GetFileName($CsvPath)

$baselineRows = New-Object System.Collections.Generic.List[object]
$signalRows = New-Object System.Collections.Generic.List[object]
$availabilityRows = New-Object System.Collections.Generic.List[object]

foreach ($row in @(Import-Csv $CsvPath)) {
    $addressId = Get-Field $row @("address_id", "addressid", "vigil_address_id")
    $locationId = Get-Field $row @("location_id", "fabric_location_id", "locationid", "block_geoid")
    $provider = Get-Field $row @("provider", "brand_name", "provider_name", "holding_company", "frn")
    $technology = Get-Field $row @("technology", "technology_code", "tech", "transmission_technology")
    $status = Get-Field $row @("status", "available", "availability", "served")
    $download = Get-Field $row @("download_mbps", "max_advertised_download_speed", "max_down", "downstream")
    $upload = Get-Field $row @("upload_mbps", "max_advertised_upload_speed", "max_up", "upstream")
    $lowLatency = Get-Field $row @("low_latency", "latency", "lowlatency")
    $brCode = Get-Field $row @("business_residential_code", "bsl_flag", "residential_business")
    $lat = Get-Field $row @("lat", "latitude", "y")
    $lon = Get-Field $row @("lon", "lng", "longitude", "x")
    $zip = Get-Field $row @("zip", "zip_code", "postal_code")

    if ([string]::IsNullOrWhiteSpace($status)) {
        $status = "yes"
    } elseif ($status -match "^(?i:true|1|yes|available|served)$") {
        $status = "yes"
    } elseif ($status -match "^(?i:false|0|no|unavailable|unserved)$") {
        $status = "no"
    } else {
        $status = "unknown"
    }

    if ([string]::IsNullOrWhiteSpace($addressId) -and $lat -and $lon -and $addresses.Count -gt 0) {
        $nearest = Get-NearestAddress ([double]$lat) ([double]$lon) $addresses $MaxAddressMatchMiles
        if ($nearest) { $addressId = $nearest.address_id }
    }

    $rawKey = Get-ContentHash "$sourceName|$locationId|$addressId|$provider|$technology|$status|$download|$upload|$lat|$lon|$zip"
    [void]$baselineRows.Add([pscustomobject]@{
        imported_at = $now.ToString("s")
        source_file = $sourceName
        address_id = $addressId
        location_id = $locationId
        provider = $provider
        technology = $technology
        status = $status
        download_mbps = $download
        upload_mbps = $upload
        low_latency = $lowLatency
        business_residential_code = $brCode
        lat = $lat
        lon = $lon
        zip = $zip
        raw_key = $rawKey
    })

    $signalType = if ("$technology $provider" -match "(?i)fiber|fttp|ftth") { "fcc_fiber_baseline" } else { "fcc_broadband_baseline" }
    $strength = if ($signalType -eq "fcc_fiber_baseline") { 3.5 } else { 2.0 }
    if ($status -eq "no") { $strength = 1.0 }

    [void]$signalRows.Add([pscustomobject]@{
        observed_at = $now.ToString("s")
        address_id = $addressId
        neighborhood = ""
        signal_type = $signalType
        strength = "{0:N2}" -f $strength
        source = "fcc_import: $sourceName"
        description = "provider=$provider; technology=$technology; status=$status; down=$download; up=$upload; location_id=$locationId"
    })

    if ($AppendAvailability -and $addressId -and $provider -and $status -in @("yes", "no", "unknown")) {
        [void]$availabilityRows.Add([pscustomobject]@{
            checked_at = $now.ToString("s")
            address_id = $addressId
            provider = "FCC:$provider"
            status = $status
            source = "fcc_import:$sourceName"
            notes = "technology=$technology; down=$download; up=$upload; location_id=$locationId"
        })
    }
}

$baselinePath = Join-Path $DataDir "fcc_broadband_baseline.csv"
$allBaseline = New-Object System.Collections.Generic.List[object]
if (Test-Path $baselinePath) {
    foreach ($row in @(Import-Csv $baselinePath)) { [void]$allBaseline.Add($row) }
}
$knownBaseline = @{}
foreach ($row in $allBaseline) {
    if ($row.raw_key) { $knownBaseline[$row.raw_key] = $true }
}
foreach ($row in $baselineRows) {
    if ($knownBaseline.ContainsKey($row.raw_key)) { continue }
    [void]$allBaseline.Add($row)
}
$allBaseline | Export-Csv $baselinePath -NoTypeInformation

$fccSignalsPath = Join-Path $DataDir "fcc_signals.csv"
$signalRows | Export-Csv $fccSignalsPath -NoTypeInformation

if ($AppendAvailability -and $availabilityRows.Count -gt 0) {
    $availabilityPath = Join-Path $DataDir "availability_checks.csv"
    if (-not (Test-Path $availabilityPath)) {
        "checked_at,address_id,provider,status,source,notes" | Set-Content -Path $availabilityPath -Encoding UTF8
    }
    $allAvailability = New-Object System.Collections.Generic.List[object]
    foreach ($row in @(Import-Csv $availabilityPath)) { [void]$allAvailability.Add($row) }
    foreach ($row in $availabilityRows) { [void]$allAvailability.Add($row) }
    $allAvailability | Export-Csv $availabilityPath -NoTypeInformation
}

$summaryPath = Join-Path $OutputDir "fcc_import_summary.csv"
$baselineRows |
    Group-Object provider,technology,status |
    ForEach-Object {
        $parts = $_.Name -split ", "
        [pscustomobject]@{
            imported_at = $now.ToString("s")
            provider = $parts[0]
            technology = if ($parts.Count -gt 1) { $parts[1] } else { "" }
            status = if ($parts.Count -gt 2) { $parts[2] } else { "" }
            rows = $_.Count
        }
    } |
    Sort-Object rows -Descending |
    Export-Csv $summaryPath -NoTypeInformation

Write-Host "FCC rows imported: $($baselineRows.Count)"
Write-Host "FCC baseline: $baselinePath"
Write-Host "FCC signals: $fccSignalsPath"
Write-Host "FCC summary: $summaryPath"
