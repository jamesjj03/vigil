param(
    [string]$ConfigDir = (Join-Path $PSScriptRoot "..\config"),
    [string]$DataDir = (Join-Path $PSScriptRoot "..\data"),
    [string]$OutputDir = (Join-Path $PSScriptRoot "..\outputs"),
    [string]$MarketId = "dayton_oh",
    [string]$LayerUrl = "https://maps.daytonohio.gov/server/rest/services/Water/City_Fiber/FeatureServer/4",
    [switch]$Append,
    [int]$PageSize = 5,
    [int]$MaxRecords = 5000,
    [int]$TimeoutSec = 45,
    [string]$UserAgent = "VIGIL-local-intelligence/0.1"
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

function Normalize-Address {
    param([string]$Address)
    return (($Address.ToUpperInvariant() -replace "[^A-Z0-9 ]+", " " -replace "\s+", " ").Trim())
}

function Get-Miles {
    param([double]$Lat1, [double]$Lon1, [double]$Lat2, [double]$Lon2)
    $latMiles = ($Lat1 - $Lat2) * 69.0
    $lonMiles = ($Lon1 - $Lon2) * 69.0 * [Math]::Max([Math]::Cos($Lat1 * [Math]::PI / 180.0), 0.1)
    return [Math]::Sqrt(($latMiles * $latMiles) + ($lonMiles * $lonMiles))
}

function Convert-WebMercatorToLonLat {
    param([double]$X, [double]$Y)
    $originShift = 20037508.34
    $lon = ($X / $originShift) * 180.0
    $lat = ($Y / $originShift) * 180.0
    $lat = 180.0 / [Math]::PI * (2.0 * [Math]::Atan([Math]::Exp($lat * [Math]::PI / 180.0)) - [Math]::PI / 2.0)
    return @{ lat = $lat; lon = $lon }
}

function Get-GeometryLatLon {
    param([object]$Geometry, [int]$Wkid)
    if ($null -eq $Geometry -or $null -eq $Geometry.x -or $null -eq $Geometry.y) { return $null }
    $x = [double]$Geometry.x
    $y = [double]$Geometry.y
    if ($Wkid -in @(3857, 102100, 102113)) {
        return Convert-WebMercatorToLonLat $x $y
    }
    if ([Math]::Abs($y) -le 90 -and [Math]::Abs($x) -le 180) {
        return @{ lat = $y; lon = $x }
    }
    return $null
}

$marketPath = Join-Path $ConfigDir "market.csv"
if (-not (Test-Path $marketPath)) { throw "Missing market config: $marketPath" }
$market = @(Import-Csv $marketPath | Where-Object { $_.market_id -eq $MarketId -and $_.enabled -match "^(?i:true|1|yes)$" } | Select-Object -First 1)
if (-not $market) { throw "Market not found or disabled: $MarketId" }

New-Item -ItemType Directory -Force -Path $DataDir, $OutputDir | Out-Null

$centerLat = [double]$market.center_lat
$centerLon = [double]$market.center_lon
$radiusMi = [double]$market.radius_mi
$now = Get-Date
$spatialWkid = 4326
$rows = New-Object System.Collections.Generic.List[object]
$availabilityRows = New-Object System.Collections.Generic.List[object]
$logRows = New-Object System.Collections.Generic.List[object]
$queryHadError = $false

try {
    $metadata = Invoke-RestMethod -Uri "$LayerUrl`?f=pjson" -Headers @{ "User-Agent" = $UserAgent } -TimeoutSec $TimeoutSec
    if ($metadata.extent -and $metadata.extent.spatialReference -and $metadata.extent.spatialReference.latestWkid) {
        $spatialWkid = [int]$metadata.extent.spatialReference.latestWkid
    } elseif ($metadata.extent -and $metadata.extent.spatialReference -and $metadata.extent.spatialReference.wkid) {
        $spatialWkid = [int]$metadata.extent.spatialReference.wkid
    }
} catch {
    [void]$logRows.Add([pscustomobject]@{
        ran_at = $now.ToString("s")
        source_id = "dayton_city_fiber_serviceable"
        status = "metadata_error"
        count = 0
        message = $_.Exception.Message
    })
}

$where = [System.Net.WebUtility]::UrlEncode("serviceable = 1 AND fulladdr IS NOT NULL")
$fields = [System.Net.WebUtility]::UrlEncode("OBJECTID,fulladdr,municipality,stateabbreviation,zipCode,serviceable,isInternetCust,businessName,type,status,serviceArea,dateofDeployment")
$offset = 0
$fetched = 0

while ($fetched -lt $MaxRecords) {
    $url = "$LayerUrl/query?where=$where&outFields=$fields&returnGeometry=true&f=json&resultOffset=$offset&resultRecordCount=$PageSize"
    try {
        $query = Invoke-RestMethod -Uri $url -Headers @{ "User-Agent" = $UserAgent } -TimeoutSec $TimeoutSec
    } catch {
        $queryHadError = $true
        [void]$logRows.Add([pscustomobject]@{
            ran_at = $now.ToString("s")
            source_id = "dayton_city_fiber_serviceable"
            status = "query_error"
            count = $fetched
            message = $_.Exception.Message
        })
        break
    }

    $features = @($query.features)
    if ($features.Count -eq 0) { break }

    foreach ($feature in $features) {
        $attrs = $feature.attributes
        $address = ([string]$attrs.fulladdr).Trim()
        if ([string]::IsNullOrWhiteSpace($address)) { continue }

        $lat = ""
        $lon = ""
        $point = Get-GeometryLatLon $feature.geometry $spatialWkid
        if ($point) {
            $distance = Get-Miles $centerLat $centerLon ([double]$point.lat) ([double]$point.lon)
            if ($distance -gt $radiusMi) { continue }
            $lat = "{0:N6}" -f [double]$point.lat
            $lon = "{0:N6}" -f [double]$point.lon
        }

        $city = if ($attrs.municipality) { [string]$attrs.municipality } else { $market.default_city }
        $state = if ($attrs.stateabbreviation) { [string]$attrs.stateabbreviation } else { $market.state }
        $zip = if ($attrs.zipCode) { [string]$attrs.zipCode } else { "" }
        $businessName = ([string]$attrs.businessName).Trim()
        $propertyType = if ($businessName) { "commercial" } else { "unknown" }
        $customerFlag = if ($null -ne $attrs.isInternetCust) { [string]$attrs.isInternetCust } else { "" }
        $deployment = if ($attrs.dateofDeployment) { [string]$attrs.dateofDeployment } else { "" }
        $normalized = Normalize-Address "$address $city $state $zip"
        $hash = Get-ContentHash "dayton_city_fiber|$normalized"
        $addressId = "dcf-$($hash.Substring(0, 12))"
        $notes = "city_fiber_serviceable; serviceable=$($attrs.serviceable); internet_customer=$customerFlag; type=$($attrs.type); status=$($attrs.status); deployment=$deployment"

        [void]$rows.Add([pscustomobject]@{
            address_id = $addressId
            address = $address
            city = $city
            state = $state
            zip = $zip
            lat = $lat
            lon = $lon
            neighborhood = if ($attrs.serviceArea) { [string]$attrs.serviceArea } else { "Unknown" }
            property_type = $propertyType
            units = "1"
            built_year = ""
            priority_notes = $notes
            source_id = "dayton_city_fiber_serviceable"
            already_customer = $customerFlag
            business_flag = if ($businessName) { "TRUE" } else { "FALSE" }
        })

        [void]$availabilityRows.Add([pscustomobject]@{
            checked_at = $now.ToString("s")
            address_id = $addressId
            provider = "dayton_city_fiber_gis"
            status = "yes"
            source = "public_arcgis: Water/City_Fiber/ServicableLocations"
            notes = $notes
        })
    }

    $fetched += $features.Count
    if ($features.Count -lt $PageSize) { break }
    $offset += $PageSize
}

$deduped = New-Object System.Collections.Generic.List[object]
$seen = @{}
foreach ($row in $rows) {
    $norm = Normalize-Address "$($row.address) $($row.city) $($row.state) $($row.zip)"
    if ($seen.ContainsKey($norm)) { continue }
    $seen[$norm] = $true
    [void]$deduped.Add($row)
}

$serviceablePath = Join-Path $OutputDir "city_fiber_serviceable.csv"
$serviceableHeaders = @("address_id","address","city","state","zip","lat","lon","neighborhood","property_type","units","built_year","priority_notes","source_id","already_customer","business_flag")
if ($deduped.Count -gt 0) {
    $deduped | Select-Object $serviceableHeaders | Export-Csv $serviceablePath -NoTypeInformation
} elseif ($queryHadError -and (Test-Path $serviceablePath)) {
    Write-Warning "City Fiber query failed and returned no rows; preserving existing serviceable CSV."
} else {
    ($serviceableHeaders -join ",") | Set-Content -Path $serviceablePath -Encoding UTF8
}

if ($Append) {
    $addressesPath = Join-Path $DataDir "addresses.csv"
    $availabilityPath = Join-Path $DataDir "availability_checks.csv"
    $addressHeaders = @("address_id","address","city","state","zip","lat","lon","neighborhood","property_type","units","built_year","priority_notes")
    $availabilityHeaders = @("checked_at","address_id","provider","status","source","notes")

    $allAddresses = New-Object System.Collections.Generic.List[object]
    $knownAddressNorms = @{}
    if (Test-Path $addressesPath) {
        foreach ($row in @(Import-Csv $addressesPath)) {
            [void]$allAddresses.Add($row)
            $norm = Normalize-Address "$($row.address) $($row.city) $($row.state) $($row.zip)"
            if ($norm) { $knownAddressNorms[$norm] = $row }
        }
    }
    foreach ($row in $deduped) {
        $norm = Normalize-Address "$($row.address) $($row.city) $($row.state) $($row.zip)"
        if ($knownAddressNorms.ContainsKey($norm)) {
            $existing = $knownAddressNorms[$norm]
            if ([string]::IsNullOrWhiteSpace([string]$existing.lat) -and $row.lat) { $existing.lat = $row.lat }
            if ([string]::IsNullOrWhiteSpace([string]$existing.lon) -and $row.lon) { $existing.lon = $row.lon }
            if ([string]::IsNullOrWhiteSpace([string]$existing.priority_notes) -or $existing.priority_notes -match "Seed row") { $existing.priority_notes = $row.priority_notes }
            continue
        }
        [void]$allAddresses.Add([pscustomobject]@{
            address_id = $row.address_id
            address = $row.address
            city = $row.city
            state = $row.state
            zip = $row.zip
            lat = $row.lat
            lon = $row.lon
            neighborhood = $row.neighborhood
            property_type = $row.property_type
            units = $row.units
            built_year = $row.built_year
            priority_notes = $row.priority_notes
        })
        $knownAddressNorms[$norm] = $row
    }
    $allAddresses | Select-Object $addressHeaders | Export-Csv $addressesPath -NoTypeInformation

    $allChecks = New-Object System.Collections.Generic.List[object]
    $knownChecks = @{}
    if (Test-Path $availabilityPath) {
        foreach ($row in @(Import-Csv $availabilityPath)) {
            [void]$allChecks.Add($row)
            $knownChecks["$($row.address_id)|$($row.provider)|$($row.status)|$($row.source)|$($row.notes)"] = $true
        }
    }
    foreach ($row in $availabilityRows) {
        $key = "$($row.address_id)|$($row.provider)|$($row.status)|$($row.source)|$($row.notes)"
        if ($knownChecks.ContainsKey($key)) { continue }
        [void]$allChecks.Add($row)
        $knownChecks[$key] = $true
    }
    $allChecks | Select-Object $availabilityHeaders | Export-Csv $availabilityPath -NoTypeInformation
}

[void]$logRows.Add([pscustomobject]@{
    ran_at = $now.ToString("s")
    source_id = "dayton_city_fiber_serviceable"
    status = "ok"
    count = $deduped.Count
    message = "Imported public serviceable locations from Water/City_Fiber layer 4 without contact fields."
})

$logPath = Join-Path $OutputDir "city_fiber_import_runs.csv"
$logHeaders = @("ran_at","source_id","status","count","message")
if ($logRows.Count -gt 0) {
    $logRows | Select-Object $logHeaders | Export-Csv $logPath -NoTypeInformation
} else {
    ($logHeaders -join ",") | Set-Content -Path $logPath -Encoding UTF8
}

Write-Host "City fiber serviceable rows: $($deduped.Count)"
Write-Host "Serviceable CSV: $serviceablePath"
Write-Host "Append mode: $Append"
