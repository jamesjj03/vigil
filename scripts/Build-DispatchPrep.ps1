param(
    [string]$ConfigDir = (Join-Path $PSScriptRoot "..\config"),
    [string]$DataDir = (Join-Path $PSScriptRoot "..\data"),
    [string]$OutputDir = (Join-Path $PSScriptRoot "..\outputs"),
    [int]$RepCount = 10,
    [int]$AddressesPerRep = 100
)

$ErrorActionPreference = "Stop"

function Read-CsvSafe {
    param([string]$Path)
    if (Test-Path $Path) { return @(Import-Csv $Path) }
    return @()
}

function Encode-Part {
    param([string]$Text)
    return [System.Net.WebUtility]::UrlEncode($Text)
}

function Apply-Template {
    param([string]$Template, [object]$Address)
    $result = $Template
    $tokens = @{
        "{address}" = Encode-Part $Address.address
        "{city}" = Encode-Part $Address.city
        "{state}" = Encode-Part $Address.state
        "{zip}" = Encode-Part $Address.zip
    }
    foreach ($key in $tokens.Keys) {
        $result = $result.Replace($key, $tokens[$key])
    }
    return $result
}

function Get-Miles {
    param([double]$Lat1, [double]$Lon1, [double]$Lat2, [double]$Lon2)
    $latMiles = ($Lat1 - $Lat2) * 69.0
    $lonMiles = ($Lon1 - $Lon2) * 69.0 * [Math]::Max([Math]::Cos($Lat1 * [Math]::PI / 180.0), 0.1)
    return [Math]::Sqrt(($latMiles * $latMiles) + ($lonMiles * $lonMiles))
}

function Get-Cell {
    param([string]$Lat, [string]$Lon)
    if ([string]::IsNullOrWhiteSpace($Lat) -or [string]::IsNullOrWhiteSpace($Lon)) { return "unmapped" }
    $latNum = [double]$Lat
    $lonNum = [double]$Lon
    return "{0:N2},{1:N2}" -f ([Math]::Floor($latNum * 100) / 100), ([Math]::Floor($lonNum * 100) / 100)
}

New-Item -ItemType Directory -Force -Path $OutputDir | Out-Null

$addresses = Read-CsvSafe (Join-Path $DataDir "addresses.csv")
$leadRows = Read-CsvSafe (Join-Path $OutputDir "lead_readiness.csv")
$providers = Read-CsvSafe (Join-Path $ConfigDir "providers.csv") |
    Where-Object { $_.enabled -match "^(?i:true|1|yes)$" }
$now = Get-Date

$leadById = @{}
foreach ($row in $leadRows) {
    if ($row.address_id) { $leadById[$row.address_id] = $row }
}

$addressRows = New-Object System.Collections.Generic.List[object]
foreach ($address in $addresses) {
    if (-not $address.address_id) { continue }
    $lead = if ($leadById.ContainsKey($address.address_id)) { $leadById[$address.address_id] } else { $null }
    $lat = if ($address.lat) { $address.lat } else { if ($lead) { $lead.lat } else { "" } }
    $lon = if ($address.lon) { $address.lon } else { if ($lead) { $lead.lon } else { "" } }
    $distance = if ($lat -and $lon) { Get-Miles 39.7589 -84.1916 ([double]$lat) ([double]$lon) } else { 9999 }
    $cell = Get-Cell $lat $lon
    $sourceTier = 0
    $notes = [string]$address.priority_notes
    if ($notes -match "overture_addresses") { $sourceTier = 1 }
    if ($notes -match "city_fiber_serviceable") { $sourceTier = 2 }

    [void]$addressRows.Add([pscustomobject]@{
        generated_at = $now.ToString("s")
        address_id = $address.address_id
        address = $address.address
        city = $address.city
        state = $address.state
        zip = $address.zip
        lat = $lat
        lon = $lon
        route_cell = $cell
        distance_from_dayton_mi = "{0:N1}" -f $distance
        readiness = if ($lead) { $lead.readiness } else { "unscored" }
        current_status = if ($lead) { $lead.current_status } else { "unknown" }
        score = if ($lead) { $lead.score } else { "0" }
        blocker_count = if ($lead) { $lead.blocker_count } else { "0" }
        source_tier = $sourceTier
        priority_notes = $notes
    })
}

$candidateAddresses = @(
    $addressRows | Where-Object {
        $_.readiness -ne "blocked" -and
        $_.current_status -ne "no" -and
        $_.priority_notes -notmatch "(?i)\b(seed|sample|demo|mock|test)\b"
    }
)

$cellStats = New-Object System.Collections.Generic.List[object]
foreach ($group in @($candidateAddresses | Group-Object route_cell)) {
    $items = @($group.Group)
    if ($group.Name -eq "unmapped") { continue }
    $avgDistance = ($items | Measure-Object {[double]$_.distance_from_dayton_mi} -Average).Average
    [void]$cellStats.Add([pscustomobject]@{
        generated_at = $now.ToString("s")
        route_cell = $group.Name
        address_count = $items.Count
        zip_count = @($items | Group-Object zip).Count
        avg_distance_from_dayton_mi = "{0:N1}" -f $avgDistance
        sample_city = (@($items | Where-Object { $_.city } | Select-Object -First 1).city)
        sample_zip = (@($items | Where-Object { $_.zip } | Select-Object -First 1).zip)
    })
}

$rankedCells = @(
    $cellStats |
        Sort-Object `
            @{ Expression = { [double]$_.avg_distance_from_dayton_mi } }, `
            @{ Expression = { -1 * [int]$_.address_count } }
)
$cellRank = @{}
$rank = 1
foreach ($cell in $rankedCells) {
    $cellRank[$cell.route_cell] = $rank
    $cell | Add-Member -NotePropertyName route_rank -NotePropertyValue $rank -Force
    $rank += 1
}

$rankedAddresses = @(
    $candidateAddresses |
        Sort-Object `
            @{ Expression = { if ($cellRank.ContainsKey($_.route_cell)) { [int]$cellRank[$_.route_cell] } else { 999999 } } }, `
            @{ Expression = { [double]$_.distance_from_dayton_mi } }, `
            city, zip, address
)

$batchRows = New-Object System.Collections.Generic.List[object]
$limit = [Math]::Min($rankedAddresses.Count, $RepCount * $AddressesPerRep)
for ($i = 0; $i -lt $limit; $i++) {
    $address = $rankedAddresses[$i]
    $repNumber = ($i % $RepCount) + 1
    $batchNumber = [Math]::Floor($i / ($RepCount * $AddressesPerRep)) + 1
    [void]$batchRows.Add([pscustomobject]@{
        generated_at = $now.ToString("s")
        batch_id = "probe-$batchNumber"
        rep_slot = "rep-$repNumber"
        route_rank = if ($cellRank.ContainsKey($address.route_cell)) { $cellRank[$address.route_cell] } else { "" }
        route_cell = $address.route_cell
        address_id = $address.address_id
        address = $address.address
        city = $address.city
        state = $address.state
        zip = $address.zip
        lat = $address.lat
        lon = $address.lon
        current_status = $address.current_status
        readiness = $address.readiness
        score = $address.score
        distance_from_dayton_mi = $address.distance_from_dayton_mi
        task = "provider_check_first"
        notes = "Do not knock until availability/property filters pass."
    })
}

$providerRows = New-Object System.Collections.Generic.List[object]
foreach ($batch in $batchRows) {
    foreach ($provider in $providers) {
        [void]$providerRows.Add([pscustomobject]@{
            generated_at = $now.ToString("s")
            batch_id = $batch.batch_id
            rep_slot = $batch.rep_slot
            route_rank = $batch.route_rank
            route_cell = $batch.route_cell
            address_id = $batch.address_id
            address = $batch.address
            city = $batch.city
            state = $batch.state
            zip = $batch.zip
            provider_id = $provider.provider_id
            provider = $provider.name
            check_url = Apply-Template $provider.check_url_template $batch
            result_status = ""
            result_notes = ""
        })
    }
}

$addressHeaders = @("generated_at","address_id","address","city","state","zip","lat","lon","route_cell","distance_from_dayton_mi","readiness","current_status","score","blocker_count","source_tier","priority_notes")
$cellHeaders = @("generated_at","route_rank","route_cell","address_count","zip_count","avg_distance_from_dayton_mi","sample_city","sample_zip")
$batchHeaders = @("generated_at","batch_id","rep_slot","route_rank","route_cell","address_id","address","city","state","zip","lat","lon","current_status","readiness","score","distance_from_dayton_mi","task","notes")
$providerHeaders = @("generated_at","batch_id","rep_slot","route_rank","route_cell","address_id","address","city","state","zip","provider_id","provider","check_url","result_status","result_notes")

$rankedAddresses | Select-Object $addressHeaders | Export-Csv (Join-Path $OutputDir "address_priority_queue.csv") -NoTypeInformation
$rankedCells | Select-Object $cellHeaders | Export-Csv (Join-Path $OutputDir "route_density.csv") -NoTypeInformation
$batchRows | Select-Object $batchHeaders | Export-Csv (Join-Path $OutputDir "rep_probe_batches.csv") -NoTypeInformation
$providerRows | Select-Object $providerHeaders | Export-Csv (Join-Path $OutputDir "provider_check_batches.csv") -NoTypeInformation

Write-Host "Address priority rows: $($rankedAddresses.Count)"
Write-Host "Route density cells: $($rankedCells.Count)"
Write-Host "Rep probe batch rows: $($batchRows.Count)"
Write-Host "Provider check batch rows: $($providerRows.Count)"
