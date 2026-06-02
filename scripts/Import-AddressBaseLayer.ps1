param(
    [string]$ConfigDir = (Join-Path $PSScriptRoot "..\config"),
    [string]$DataDir = (Join-Path $PSScriptRoot "..\data"),
    [string]$OutputDir = (Join-Path $PSScriptRoot "..\outputs"),
    [string]$MarketId = "dayton_oh",
    [switch]$Append,
    [int]$PageSize = 1000,
    [int]$MaxRecords = 50000,
    [int]$TimeoutSec = 60,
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

function Get-Slug {
    param([string]$Value)
    $slug = ($Value.ToLowerInvariant() -replace "[^a-z0-9]+", "-").Trim("-")
    if ($slug.Length -gt 28) { return $slug.Substring(0, 28).Trim("-") }
    if ([string]::IsNullOrWhiteSpace($slug)) { return "market" }
    return $slug
}

function Split-Candidates {
    param([string]$Value)
    if ([string]::IsNullOrWhiteSpace($Value)) { return @() }
    return @($Value -split ";" | ForEach-Object { $_.Trim() } | Where-Object { $_ })
}

function Get-FirstAttr {
    param([object]$Attributes, [array]$Candidates)
    if ($null -eq $Attributes) { return "" }
    $props = @($Attributes.PSObject.Properties)
    foreach ($candidate in $Candidates) {
        foreach ($prop in $props) {
            if ($prop.Name -ieq $candidate -and -not [string]::IsNullOrWhiteSpace([string]$prop.Value)) {
                return ([string]$prop.Value).Trim()
            }
        }
    }
    return ""
}

function Convert-WebMercatorToLonLat {
    param([double]$X, [double]$Y)
    $originShift = 20037508.34
    $lon = ($X / $originShift) * 180.0
    $lat = ($Y / $originShift) * 180.0
    $lat = 180.0 / [Math]::PI * (2.0 * [Math]::Atan([Math]::Exp($lat * [Math]::PI / 180.0)) - [Math]::PI / 2.0)
    return @{ lat = $lat; lon = $lon }
}

function Get-GeometryPoint {
    param([object]$Geometry)
    if ($null -eq $Geometry) { return $null }
    if ($null -ne $Geometry.x -and $null -ne $Geometry.y) {
        return @{ x = [double]$Geometry.x; y = [double]$Geometry.y }
    }
    if ($Geometry.points -and $Geometry.points.Count -gt 0) {
        return @{ x = [double]$Geometry.points[0][0]; y = [double]$Geometry.points[0][1] }
    }
    if ($Geometry.paths -and $Geometry.paths.Count -gt 0 -and $Geometry.paths[0].Count -gt 0) {
        return @{ x = [double]$Geometry.paths[0][0][0]; y = [double]$Geometry.paths[0][0][1] }
    }
    if ($Geometry.rings -and $Geometry.rings.Count -gt 0 -and $Geometry.rings[0].Count -gt 0) {
        $xs = New-Object System.Collections.Generic.List[double]
        $ys = New-Object System.Collections.Generic.List[double]
        foreach ($point in $Geometry.rings[0]) {
            [void]$xs.Add([double]$point[0])
            [void]$ys.Add([double]$point[1])
        }
        return @{
            x = (($xs | Measure-Object -Average).Average)
            y = (($ys | Measure-Object -Average).Average)
        }
    }
    return $null
}

function Normalize-Address {
    param([string]$Address)
    return (($Address.ToUpperInvariant() -replace "[^A-Z0-9 ]+", " " -replace "\s+", " ").Trim())
}

function Invoke-ArcGisQuery {
    param(
        [string]$LayerUrl,
        [string]$Where,
        [string]$OutFields,
        [int]$Offset,
        [int]$PageSize,
        [int]$TimeoutSec,
        [string]$UserAgent
    )
    $encodedWhere = [System.Net.WebUtility]::UrlEncode($Where)
    $encodedFields = [System.Net.WebUtility]::UrlEncode($OutFields)
    $url = "$LayerUrl/query?where=$encodedWhere&outFields=$encodedFields&returnGeometry=true&f=json&resultOffset=$Offset&resultRecordCount=$PageSize"
    return Invoke-RestMethod -Uri $url -Headers @{ "User-Agent" = $UserAgent } -TimeoutSec $TimeoutSec
}

$sourcePath = Join-Path $ConfigDir "address_import_sources.csv"
$marketPath = Join-Path $ConfigDir "market.csv"
if (-not (Test-Path $sourcePath)) { throw "Missing address import source config: $sourcePath" }
if (-not (Test-Path $marketPath)) { throw "Missing market config: $marketPath" }

New-Item -ItemType Directory -Force -Path $DataDir, $OutputDir | Out-Null

$market = @(Import-Csv $marketPath | Where-Object { $_.market_id -eq $MarketId -and $_.enabled -match "^(?i:true|1|yes)$" } | Select-Object -First 1)
if (-not $market) { throw "Market not found or disabled: $MarketId" }
$marketSlug = Get-Slug $market.market_id

$sources = @(Import-Csv $sourcePath | Where-Object { $_.enabled -match "^(?i:true|1|yes)$" })
$imported = New-Object System.Collections.Generic.List[object]
$logRows = New-Object System.Collections.Generic.List[object]
$now = Get-Date

foreach ($source in $sources) {
    $layerIds = @(($source.layer_ids -split "[;,\s]+") | Where-Object { $_ -ne "" })
    if ($layerIds.Count -eq 0) { $layerIds = @("0") }
    foreach ($layerId in $layerIds) {
        $layerUrl = "$($source.url.TrimEnd('/'))/$layerId"
        $where = if ($source.where) { $source.where } else { "1=1" }
        $outFields = if ($source.out_fields) { $source.out_fields } else { "*" }
        $offset = 0
        $totalForLayer = 0
        $spatialWkid = 4326

        try {
            $metaUrl = "$layerUrl`?f=pjson"
            $metadata = Invoke-RestMethod -Uri $metaUrl -Headers @{ "User-Agent" = $UserAgent } -TimeoutSec $TimeoutSec
            if ($metadata.extent -and $metadata.extent.spatialReference -and $metadata.extent.spatialReference.latestWkid) {
                $spatialWkid = [int]$metadata.extent.spatialReference.latestWkid
            } elseif ($metadata.extent -and $metadata.extent.spatialReference -and $metadata.extent.spatialReference.wkid) {
                $spatialWkid = [int]$metadata.extent.spatialReference.wkid
            }
        } catch {
            [void]$logRows.Add([pscustomobject]@{
                ran_at = $now.ToString("s")
                source_id = $source.source_id
                layer_url = $layerUrl
                status = "metadata_error"
                count = 0
                message = $_.Exception.Message
            })
        }

        while ($totalForLayer -lt $MaxRecords) {
            try {
                $query = Invoke-ArcGisQuery $layerUrl $where $outFields $offset $PageSize $TimeoutSec $UserAgent
            } catch {
                [void]$logRows.Add([pscustomobject]@{
                    ran_at = $now.ToString("s")
                    source_id = $source.source_id
                    layer_url = $layerUrl
                    status = "query_error"
                    count = $totalForLayer
                    message = $_.Exception.Message
                })
                break
            }

            $features = @($query.features)
            if ($features.Count -eq 0) { break }

            foreach ($feature in $features) {
                $attrs = $feature.attributes
                $address = Get-FirstAttr $attrs (Split-Candidates $source.address_fields)
                if ([string]::IsNullOrWhiteSpace($address)) { continue }

                $city = Get-FirstAttr $attrs (Split-Candidates $source.city_fields)
                if ([string]::IsNullOrWhiteSpace($city)) { $city = $market.default_city }
                $state = Get-FirstAttr $attrs (Split-Candidates $source.state_fields)
                if ([string]::IsNullOrWhiteSpace($state)) { $state = $market.state }
                $zip = Get-FirstAttr $attrs (Split-Candidates $source.zip_fields)
                $neighborhood = Get-FirstAttr $attrs (Split-Candidates $source.neighborhood_fields)
                if ([string]::IsNullOrWhiteSpace($neighborhood)) { $neighborhood = "Unknown" }
                $propertyType = Get-FirstAttr $attrs (Split-Candidates $source.property_type_fields)
                if ([string]::IsNullOrWhiteSpace($propertyType)) { $propertyType = "unknown" }
                $units = Get-FirstAttr $attrs (Split-Candidates $source.units_fields)
                if ([string]::IsNullOrWhiteSpace($units)) { $units = "1" }
                $builtYear = Get-FirstAttr $attrs (Split-Candidates $source.built_year_fields)

                $lat = ""
                $lon = ""
                $point = Get-GeometryPoint $feature.geometry
                if ($point) {
                    if ($spatialWkid -in @(3857, 102100, 102113)) {
                        $converted = Convert-WebMercatorToLonLat $point.x $point.y
                        $lat = "{0:N6}" -f $converted.lat
                        $lon = "{0:N6}" -f $converted.lon
                    } elseif ([Math]::Abs($point.y) -le 90 -and [Math]::Abs($point.x) -le 180) {
                        $lat = "{0:N6}" -f $point.y
                        $lon = "{0:N6}" -f $point.x
                    }
                }

                $normalized = Normalize-Address "$address $city $state $zip"
                $hash = Get-ContentHash "$MarketId|$normalized"
                $addressId = "$marketSlug-$($hash.Substring(0, 10))"

                [void]$imported.Add([pscustomobject]@{
                    address_id = $addressId
                    address = $address
                    city = $city
                    state = $state
                    zip = $zip
                    lat = $lat
                    lon = $lon
                    neighborhood = $neighborhood
                    property_type = $propertyType
                    units = $units
                    built_year = $builtYear
                    priority_notes = "imported:$($source.source_id)"
                    normalized_address = $normalized
                    source_id = $source.source_id
                })
                $totalForLayer += 1
            }

            if ($features.Count -lt $PageSize) { break }
            $offset += $PageSize
        }

        [void]$logRows.Add([pscustomobject]@{
            ran_at = $now.ToString("s")
            source_id = $source.source_id
            layer_url = $layerUrl
            status = "ok"
            count = $totalForLayer
            message = "address layer scanned"
        })
    }
}

$deduped = New-Object System.Collections.Generic.List[object]
$seen = @{}
foreach ($row in $imported) {
    if ($seen.ContainsKey($row.normalized_address)) { continue }
    $seen[$row.normalized_address] = $true
    [void]$deduped.Add($row)
}

$importPath = Join-Path $OutputDir "address_import_candidates.csv"
$candidateHeaders = @("address_id","address","city","state","zip","lat","lon","neighborhood","property_type","units","built_year","priority_notes","source_id")
if ($deduped.Count -gt 0) {
    $deduped |
        Select-Object $candidateHeaders |
        Export-Csv $importPath -NoTypeInformation
} else {
    ($candidateHeaders -join ",") | Set-Content -Path $importPath -Encoding UTF8
}

$logPath = Join-Path $OutputDir "address_import_runs.csv"
$allLogs = New-Object System.Collections.Generic.List[object]
if (Test-Path $logPath) {
    foreach ($row in @(Import-Csv $logPath)) { [void]$allLogs.Add($row) }
}
foreach ($row in @($logRows)) { [void]$allLogs.Add($row) }
$logHeaders = @("ran_at","source_id","layer_url","status","count","message")
if ($allLogs.Count -gt 0) {
    $allLogs | Select-Object $logHeaders | Export-Csv $logPath -NoTypeInformation
} else {
    ($logHeaders -join ",") | Set-Content -Path $logPath -Encoding UTF8
}

if ($Append) {
    $addressesPath = Join-Path $DataDir "addresses.csv"
    $headers = @("address_id","address","city","state","zip","lat","lon","neighborhood","property_type","units","built_year","priority_notes")
    $all = New-Object System.Collections.Generic.List[object]
    $knownIds = @{}
    $knownNorm = @{}

    if (Test-Path $addressesPath) {
        foreach ($row in @(Import-Csv $addressesPath)) {
            [void]$all.Add($row)
            if ($row.address_id) { $knownIds[$row.address_id] = $true }
            $norm = Normalize-Address "$($row.address) $($row.city) $($row.state) $($row.zip)"
            if ($norm) { $knownNorm[$norm] = $true }
        }
    }

    foreach ($row in $deduped) {
        if ($knownIds.ContainsKey($row.address_id) -or $knownNorm.ContainsKey($row.normalized_address)) { continue }
        [void]$all.Add([pscustomobject]@{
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
        $knownIds[$row.address_id] = $true
        $knownNorm[$row.normalized_address] = $true
    }

    $all | Select-Object $headers | Export-Csv $addressesPath -NoTypeInformation
    Write-Host "Merged addresses into: $addressesPath"
}

Write-Host "Imported candidates: $($deduped.Count)"
Write-Host "Candidate CSV: $importPath"
Write-Host "Run log: $logPath"
