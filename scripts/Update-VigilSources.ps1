param(
    [string]$ConfigDir = (Join-Path $PSScriptRoot "..\config"),
    [string]$DataDir = (Join-Path $PSScriptRoot "..\data"),
    [string]$OutputDir = (Join-Path $PSScriptRoot "..\outputs"),
    [int]$RequestTimeoutSec = 30,
    [int]$MaxDocs = 250,
    [string]$UserAgent = "VIGIL-local-intelligence/0.1",
    [switch]$AppendRawSignals
)

$ErrorActionPreference = "Stop"

function Get-Slug {
    param([string]$Value)
    $slug = ($Value -replace "https?://", "" -replace "[^A-Za-z0-9]+", "-").Trim("-")
    if ($slug.Length -gt 90) { return $slug.Substring(0, 90) }
    if ([string]::IsNullOrWhiteSpace($slug)) { return "source" }
    return $slug
}

function Escape-Html {
    param([string]$Text)
    return [System.Net.WebUtility]::HtmlEncode($Text)
}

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

function Resolve-LinkUrl {
    param([string]$BaseUrl, [string]$Href)
    if ([string]::IsNullOrWhiteSpace($Href)) { return $null }
    if ($Href.StartsWith("#")) { return $null }
    try {
        return ([System.Uri]::new([System.Uri]$BaseUrl, $Href)).AbsoluteUri
    } catch {
        return $null
    }
}

function ConvertFrom-HtmlText {
    param([string]$Html)
    $clean = [regex]::Replace($Html, "(?is)<script\b.*?</script>", " ")
    $clean = [regex]::Replace($clean, "(?is)<style\b.*?</style>", " ")
    $clean = [regex]::Replace($clean, "(?is)<[^>]+>", " ")
    $clean = [System.Net.WebUtility]::HtmlDecode($clean)
    return [regex]::Replace($clean, "\s+", " ").Trim()
}

function Get-HtmlLinks {
    param([string]$BaseUrl, [string]$Html)
    $links = New-Object System.Collections.Generic.List[object]
    $pattern = "(?is)<a\b[^>]*href\s*=\s*[""'](?<href>[^""']+)[""'][^>]*>(?<text>.*?)</a>"
    foreach ($match in [regex]::Matches($Html, $pattern)) {
        $url = Resolve-LinkUrl $BaseUrl $match.Groups["href"].Value
        if (-not $url) { continue }
        $text = ConvertFrom-HtmlText $match.Groups["text"].Value
        [void]$links.Add([pscustomobject]@{
            Url = $url
            Text = $text
        })
    }
    return $links
}

function Get-PdfTextIfAvailable {
    param([string]$Path)
    $pdftotext = Get-Command pdftotext -ErrorAction SilentlyContinue
    if (-not $pdftotext) { return "" }
    $textPath = "$Path.txt"
    try {
        & $pdftotext.Source -layout $Path $textPath | Out-Null
        if (Test-Path $textPath) {
            return Get-Content -Raw -Path $textPath
        }
    } catch {
        return ""
    }
    return ""
}

function Find-Neighborhood {
    param([string]$Text, [array]$Terms)
    $lower = $Text.ToLowerInvariant()
    foreach ($term in $Terms) {
        if (-not $term.term) { continue }
        if ($lower.Contains($term.term.ToLowerInvariant())) {
            return $term.neighborhood
        }
    }
    return ""
}

function Get-KeywordHits {
    param([string]$Text, [array]$Keywords)
    $hits = New-Object System.Collections.Generic.List[object]
    $lower = $Text.ToLowerInvariant()
    foreach ($keyword in $Keywords) {
        if (-not $keyword.keyword) { continue }
        $needle = $keyword.keyword.ToLowerInvariant()
        $index = $lower.IndexOf($needle)
        if ($index -lt 0) { continue }

        $start = [Math]::Max($index - 120, 0)
        $length = [Math]::Min(280, $Text.Length - $start)
        $snippet = $Text.Substring($start, $length)
        $snippet = [regex]::Replace($snippet, "\s+", " ").Trim()

        [void]$hits.Add([pscustomobject]@{
            Keyword = $keyword.keyword
            SignalType = $keyword.signal_type
            Strength = [double]$keyword.strength
            Description = $keyword.description
            Snippet = $snippet
        })
    }
    return $hits
}

function Add-DetectedHit {
    param(
        [System.Collections.Generic.List[object]]$HitRows,
        [hashtable]$KnownHashes,
        [datetime]$Now,
        [object]$Source,
        [string]$Url,
        [string]$Title,
        [string]$RawPath,
        [object]$Hit,
        [string]$Neighborhood,
        [double]$BaseStrength
    )

    $hashInput = "$($Source.source_id)|$Url|$($Hit.Keyword)|$($Hit.Snippet)"
    $hash = Get-ContentHash $hashInput
    if ($KnownHashes.ContainsKey($hash)) { return }
    $KnownHashes[$hash] = $true

    $strength = [Math]::Min([Math]::Max([double]$Hit.Strength, $BaseStrength), 5.0)
    [void]$HitRows.Add([pscustomobject]@{
        observed_at = $Now.ToString("s")
        source_id = $Source.source_id
        source_name = $Source.name
        url = $Url
        content_hash = $hash
        signal_type = $Hit.SignalType
        strength = $strength
        neighborhood = $Neighborhood
        keyword = $Hit.Keyword
        title = $Title
        snippet = $Hit.Snippet
        raw_path = $RawPath
        lat = ""
        lon = ""
        status = "new"
    })
}

function Add-GenericSourceHit {
    param(
        [System.Collections.Generic.List[object]]$HitRows,
        [hashtable]$KnownHashes,
        [datetime]$Now,
        [object]$Source,
        [string]$Url,
        [string]$Title,
        [string]$RawPath,
        [string]$Description,
        [string]$Neighborhood,
        [double]$BaseStrength,
        [string]$Lat = "",
        [string]$Lon = ""
    )

    $hashInput = "$($Source.source_id)|$Url|$Title|$Description|$Lat|$Lon"
    $hash = Get-ContentHash $hashInput
    if ($KnownHashes.ContainsKey($hash)) { return }
    $KnownHashes[$hash] = $true

    [void]$HitRows.Add([pscustomobject]@{
        observed_at = $Now.ToString("s")
        source_id = $Source.source_id
        source_name = $Source.name
        url = $Url
        content_hash = $hash
        signal_type = $Source.signal_type
        strength = $BaseStrength
        neighborhood = $Neighborhood
        keyword = ""
        title = $Title
        snippet = $Description
        raw_path = $RawPath
        lat = $Lat
        lon = $Lon
        status = "new"
    })
}

function Invoke-SourceUrl {
    param([string]$Url, [string]$UserAgent, [int]$TimeoutSec)
    return Invoke-WebRequest -Uri $Url -UseBasicParsing -Headers @{ "User-Agent" = $UserAgent } -TimeoutSec $TimeoutSec
}

function Save-RawText {
    param([string]$RawDir, [string]$SourceId, [string]$Url, [string]$Text)
    $path = Join-Path $RawDir "$SourceId-$((Get-Slug $Url)).txt"
    Set-Content -Path $path -Value $Text -Encoding UTF8
    return $path
}

function Save-RawBytes {
    param([string]$RawDir, [string]$SourceId, [string]$Url, [byte[]]$Bytes)
    $extension = [System.IO.Path]::GetExtension(([System.Uri]$Url).AbsolutePath)
    if ([string]::IsNullOrWhiteSpace($extension)) { $extension = ".bin" }
    $path = Join-Path $RawDir "$SourceId-$((Get-Slug $Url))$extension"
    [System.IO.File]::WriteAllBytes($path, $Bytes)
    return $path
}

function Get-ArcGisMetadataUrl {
    param([string]$Url)
    if ($Url.Contains("?")) { return "$Url&f=pjson" }
    return "$Url`?f=pjson"
}

function Invoke-ArcGisSource {
    param(
        [object]$Source,
        [array]$Keywords,
        [array]$NeighborhoodTerms,
        [hashtable]$KnownHashes,
        [System.Collections.Generic.List[object]]$HitRows,
        [System.Collections.Generic.List[object]]$RunRows,
        [datetime]$Now,
        [string]$RawDir,
        [string]$UserAgent,
        [int]$TimeoutSec
    )

    $metaUrl = Get-ArcGisMetadataUrl $Source.url
    try {
        $metadata = Invoke-RestMethod -Uri $metaUrl -Headers @{ "User-Agent" = $UserAgent } -TimeoutSec $TimeoutSec
        $metadataText = $metadata | ConvertTo-Json -Depth 8
        $rawPath = Save-RawText $RawDir $Source.source_id $metaUrl $metadataText
        $title = if ($metadata.mapName) { $metadata.mapName } elseif ($metadata.name) { $metadata.name } else { $Source.name }
        $hits = Get-KeywordHits $metadataText $Keywords
        $neighborhood = Find-Neighborhood "$title $metadataText $($Source.url)" $NeighborhoodTerms
        foreach ($hit in $hits) {
            Add-DetectedHit $HitRows $KnownHashes $Now $Source $metaUrl $title $rawPath $hit $neighborhood ([double]$Source.base_strength)
        }

        if ($Source.signal_type -match "fiber|address|layer|arcgis") {
            Add-GenericSourceHit $HitRows $KnownHashes $Now $Source $Source.url $title $rawPath "ArcGIS service is reachable and publicly describes layers/tables." $neighborhood ([double]$Source.base_strength)
        }

        $layers = @()
        if ($metadata.layers) { $layers += @($metadata.layers) }
        if ($metadata.tables) { $layers += @($metadata.tables) }
        foreach ($layer in ($layers | Select-Object -First 12)) {
            if ($null -eq $layer.id) { continue }
            $queryUrl = "$($Source.url)/$($layer.id)/query?where=1%3D1&outFields=*&returnGeometry=true&f=json&resultRecordCount=100"
            try {
                $query = Invoke-RestMethod -Uri $queryUrl -Headers @{ "User-Agent" = $UserAgent } -TimeoutSec $TimeoutSec
                $queryText = $query | ConvertTo-Json -Depth 10
                $layerRawPath = Save-RawText $RawDir $Source.source_id $queryUrl $queryText
                $layerTitle = "$title / $($layer.name)"
                $layerHits = Get-KeywordHits $queryText $Keywords
                foreach ($hit in $layerHits) {
                    Add-DetectedHit $HitRows $KnownHashes $Now $Source $queryUrl $layerTitle $layerRawPath $hit $neighborhood ([double]$Source.base_strength)
                }
                if ($Source.signal_type -match "fiber") {
                    foreach ($feature in @($query.features | Select-Object -First 50)) {
                        $lat = ""
                        $lon = ""
                        if ($feature.geometry -and $null -ne $feature.geometry.y -and $null -ne $feature.geometry.x) {
                            $gy = [double]$feature.geometry.y
                            $gx = [double]$feature.geometry.x
                            if ([Math]::Abs($gy) -le 90 -and [Math]::Abs($gx) -le 180) {
                                $lat = [string]$gy
                                $lon = [string]$gx
                            }
                        }
                        $description = "Public GIS feature from $layerTitle"
                        Add-GenericSourceHit $HitRows $KnownHashes $Now $Source $queryUrl $layerTitle $layerRawPath $description $neighborhood ([double]$Source.base_strength) $lat $lon
                    }
                }
            } catch {
                [void]$RunRows.Add([pscustomobject]@{
                    ran_at = $Now.ToString("s")
                    source_id = $Source.source_id
                    url = $queryUrl
                    status = "layer_error"
                    message = $_.Exception.Message
                })
            }
        }

        [void]$RunRows.Add([pscustomobject]@{
            ran_at = $Now.ToString("s")
            source_id = $Source.source_id
            url = $Source.url
            status = "ok"
            message = "arcgis source scanned"
        })
    } catch {
        [void]$RunRows.Add([pscustomobject]@{
            ran_at = $Now.ToString("s")
            source_id = $Source.source_id
            url = $Source.url
            status = "error"
            message = $_.Exception.Message
        })
    }
}

$sourcePath = Join-Path $ConfigDir "sources.csv"
$keywordPath = Join-Path $ConfigDir "keywords.csv"
$neighborhoodPath = Join-Path $ConfigDir "neighborhood_terms.csv"

foreach ($path in @($sourcePath, $keywordPath, $neighborhoodPath)) {
    if (-not (Test-Path $path)) { throw "Missing config file: $path" }
}

New-Item -ItemType Directory -Force -Path $DataDir, $OutputDir | Out-Null
$rawRoot = Join-Path $DataDir "raw"
$runRawDir = Join-Path $rawRoot (Get-Date -Format "yyyyMMdd-HHmmss")
New-Item -ItemType Directory -Force -Path $runRawDir | Out-Null

$sources = Import-Csv $sourcePath | Where-Object { $_.enabled -match "^(?i:true|1|yes)$" }
$keywords = Import-Csv $keywordPath
$neighborhoodTerms = Import-Csv $neighborhoodPath
$now = Get-Date

$sourceHitsPath = Join-Path $DataDir "source_hits.csv"
$knownHashes = @{}
if (Test-Path $sourceHitsPath) {
    Import-Csv $sourceHitsPath | ForEach-Object {
        if ($_.content_hash) { $knownHashes[$_.content_hash] = $true }
    }
}

$hitRows = New-Object System.Collections.Generic.List[object]
$runRows = New-Object System.Collections.Generic.List[object]
$docsScanned = 0

foreach ($source in $sources) {
    if ($docsScanned -ge $MaxDocs) { break }
    $baseStrength = if ($source.base_strength) { [double]$source.base_strength } else { 1.0 }
    if ($source.kind -eq "arcgis") {
        Invoke-ArcGisSource $source $keywords $neighborhoodTerms $knownHashes $hitRows $runRows $now $runRawDir $UserAgent $RequestTimeoutSec
        continue
    }

    try {
        $response = Invoke-SourceUrl $source.url $UserAgent $RequestTimeoutSec
        $html = [string]$response.Content
        $text = ConvertFrom-HtmlText $html
        $rawPath = Save-RawText $runRawDir $source.source_id $source.url $text
        $hits = Get-KeywordHits $text $keywords
        $neighborhood = Find-Neighborhood "$($source.name) $($source.url) $text" $neighborhoodTerms
        foreach ($hit in $hits) {
            Add-DetectedHit $hitRows $knownHashes $now $source $source.url $source.name $rawPath $hit $neighborhood $baseStrength
        }
        $docsScanned += 1

        if ($source.crawl_links -match "^(?i:true|1|yes)$") {
            $include = if ($source.include_regex) { [regex]$source.include_regex } else { $null }
            $exclude = if ($source.exclude_regex) { [regex]$source.exclude_regex } else { $null }
            $maxLinks = if ($source.max_links) { [int]$source.max_links } else { 25 }
            $links = Get-HtmlLinks $source.url $html
            $filtered = New-Object System.Collections.Generic.List[object]
            foreach ($link in $links) {
                $haystack = "$($link.Url) $($link.Text)"
                if ($include -and -not $include.IsMatch($haystack)) { continue }
                if ($exclude -and $exclude.IsMatch($haystack)) { continue }
                [void]$filtered.Add($link)
            }

            foreach ($link in ($filtered | Select-Object -First $maxLinks)) {
                if ($docsScanned -ge $MaxDocs) { break }
                try {
                    $childText = ""
                    $childRawPath = ""
                    if ($link.Url -match "\.pdf($|\?)") {
                        $childRawPath = Join-Path $runRawDir "$($source.source_id)-$((Get-Slug $link.Url)).pdf"
                        Invoke-WebRequest -Uri $link.Url -UseBasicParsing -Headers @{ "User-Agent" = $UserAgent } -TimeoutSec $RequestTimeoutSec -OutFile $childRawPath
                        $childText = "$($link.Text) $($link.Url) $(Get-PdfTextIfAvailable $childRawPath)"
                    } else {
                        $child = Invoke-SourceUrl $link.Url $UserAgent $RequestTimeoutSec
                        $contentType = [string]$child.Headers["Content-Type"]
                        if ($contentType -match "pdf") {
                        $bytes = $child.Content
                        if ($bytes -is [string]) {
                            $bytes = [System.Text.Encoding]::UTF8.GetBytes($bytes)
                        }
                        $childRawPath = Save-RawBytes $runRawDir $source.source_id $link.Url $bytes
                        $childText = "$($link.Text) $($link.Url) $(Get-PdfTextIfAvailable $childRawPath)"
                        } else {
                        $childText = ConvertFrom-HtmlText ([string]$child.Content)
                        $childRawPath = Save-RawText $runRawDir $source.source_id $link.Url $childText
                        }
                    }
                    $childTitle = if ($link.Text) { $link.Text } else { $link.Url }
                    $childHits = Get-KeywordHits $childText $keywords
                    $childNeighborhood = Find-Neighborhood "$childTitle $($link.Url) $childText" $neighborhoodTerms
                    foreach ($hit in $childHits) {
                        Add-DetectedHit $hitRows $knownHashes $now $source $link.Url $childTitle $childRawPath $hit $childNeighborhood $baseStrength
                    }
                    $docsScanned += 1
                } catch {
                    [void]$runRows.Add([pscustomobject]@{
                        ran_at = $now.ToString("s")
                        source_id = $source.source_id
                        url = $link.Url
                        status = "child_error"
                        message = $_.Exception.Message
                    })
                }
            }
        }

        [void]$runRows.Add([pscustomobject]@{
            ran_at = $now.ToString("s")
            source_id = $source.source_id
            url = $source.url
            status = "ok"
            message = "source scanned"
        })
    } catch {
        [void]$runRows.Add([pscustomobject]@{
            ran_at = $now.ToString("s")
            source_id = $source.source_id
            url = $source.url
            status = "error"
            message = $_.Exception.Message
        })
    }
}

$sourceHitHeaders = @(
    "observed_at",
    "source_id",
    "source_name",
    "url",
    "content_hash",
    "signal_type",
    "strength",
    "neighborhood",
    "keyword",
    "title",
    "snippet",
    "raw_path",
    "lat",
    "lon",
    "status"
)

$allSourceHits = New-Object System.Collections.Generic.List[object]
if (Test-Path $sourceHitsPath) {
    foreach ($row in @(Import-Csv $sourceHitsPath)) {
        [void]$allSourceHits.Add($row)
    }
}
foreach ($row in @($hitRows)) {
    [void]$allSourceHits.Add($row)
}
if ($allSourceHits.Count -gt 0) {
    $allSourceHits | Select-Object $sourceHitHeaders | Export-Csv $sourceHitsPath -NoTypeInformation
} else {
    ($sourceHitHeaders -join ",") | Set-Content -Path $sourceHitsPath -Encoding UTF8
}

$signalsPath = Join-Path $DataDir "signals.csv"
if (-not (Test-Path $signalsPath)) {
    "observed_at,address_id,neighborhood,signal_type,strength,source,description" | Set-Content -Path $signalsPath -Encoding UTF8
}

$newSignals = @($hitRows | ForEach-Object {
    [pscustomobject]@{
        observed_at = $_.observed_at
        address_id = ""
        neighborhood = $_.neighborhood
        signal_type = $_.signal_type
        strength = $_.strength
        source = "$($_.source_id): $($_.url)"
        description = if ($_.keyword) { "$($_.keyword): $($_.snippet)" } else { $_.snippet }
    }
})

if ($AppendRawSignals -and $newSignals.Count -gt 0) {
    $allSignals = New-Object System.Collections.Generic.List[object]
    foreach ($row in @(Import-Csv $signalsPath)) {
        [void]$allSignals.Add($row)
    }
    foreach ($row in $newSignals) {
        [void]$allSignals.Add($row)
    }
    $allSignals | Export-Csv $signalsPath -NoTypeInformation
}

$runLogPath = Join-Path $OutputDir "source_runs.csv"
$allRunRows = New-Object System.Collections.Generic.List[object]
if (Test-Path $runLogPath) {
    foreach ($row in @(Import-Csv $runLogPath)) {
        [void]$allRunRows.Add($row)
    }
}
foreach ($row in @($runRows)) {
    [void]$allRunRows.Add($row)
}
$runHeaders = @("ran_at", "source_id", "url", "status", "message")
if ($allRunRows.Count -gt 0) {
    $allRunRows | Select-Object $runHeaders | Export-Csv $runLogPath -NoTypeInformation
} else {
    ($runHeaders -join ",") | Set-Content -Path $runLogPath -Encoding UTF8
}

$latestHitsPath = Join-Path $OutputDir "latest_source_hits.csv"
if ($hitRows.Count -gt 0) {
    $hitRows | Select-Object $sourceHitHeaders | Export-Csv $latestHitsPath -NoTypeInformation
} else {
    ($sourceHitHeaders -join ",") | Set-Content -Path $latestHitsPath -Encoding UTF8
}

$hitTableRows = New-Object System.Collections.Generic.List[string]
foreach ($hit in ($hitRows | Select-Object -First 200)) {
    $sourceName = Escape-Html $hit.source_name
    $signalType = Escape-Html $hit.signal_type
    $neighborhood = Escape-Html $hit.neighborhood
    $keyword = Escape-Html $hit.keyword
    $title = Escape-Html $hit.title
    $snippet = Escape-Html $hit.snippet
    $url = Escape-Html $hit.url
    [void]$hitTableRows.Add(@"
<tr>
  <td>$sourceName</td>
  <td>$signalType</td>
  <td>$($hit.strength)</td>
  <td>$neighborhood</td>
  <td>$keyword</td>
  <td><a href="$url" target="_blank" rel="noreferrer">$title</a><div>$snippet</div></td>
</tr>
"@)
}

$runTableRows = New-Object System.Collections.Generic.List[string]
foreach ($run in ($runRows | Select-Object -First 200)) {
    $sourceId = Escape-Html $run.source_id
    $status = Escape-Html $run.status
    $message = Escape-Html $run.message
    $url = Escape-Html $run.url
    [void]$runTableRows.Add(@"
<tr>
  <td>$sourceId</td>
  <td>$status</td>
  <td><a href="$url" target="_blank" rel="noreferrer">$url</a></td>
  <td>$message</td>
</tr>
"@)
}

$dashboardHtml = @"
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>VIGIL Source Dashboard</title>
  <style>
    body { margin: 0; padding: 24px; background: #0b1110; color: #e8efec; font-family: Arial, Helvetica, sans-serif; }
    h1 { margin: 0 0 6px; font-size: 24px; }
    h2 { margin: 28px 0 10px; font-size: 16px; }
    p { margin: 0 0 18px; color: #91a39d; }
    table { width: 100%; border-collapse: collapse; background: #111a18; }
    th, td { padding: 10px; border-bottom: 1px solid #243532; text-align: left; vertical-align: top; font-size: 13px; }
    th { color: #9fb2ac; font-size: 12px; text-transform: uppercase; }
    a { color: #3be0aa; }
    td div { color: #91a39d; margin-top: 4px; line-height: 1.35; }
  </style>
</head>
<body>
  <h1>VIGIL Source Dashboard</h1>
  <p>Run time: $($now.ToString("s")). New hits: $($hitRows.Count). Raw snapshots: $runRawDir</p>
  <h2>New Hits</h2>
  <table>
    <thead>
      <tr>
        <th>Source</th>
        <th>Signal</th>
        <th>Strength</th>
        <th>Area</th>
        <th>Keyword</th>
        <th>Evidence</th>
      </tr>
    </thead>
    <tbody>
      $($hitTableRows -join "`n")
    </tbody>
  </table>
  <h2>Run Log</h2>
  <table>
    <thead>
      <tr>
        <th>Source ID</th>
        <th>Status</th>
        <th>URL</th>
        <th>Message</th>
      </tr>
    </thead>
    <tbody>
      $($runTableRows -join "`n")
    </tbody>
  </table>
</body>
</html>
"@

Set-Content -Path (Join-Path $OutputDir "source-dashboard.html") -Value $dashboardHtml -Encoding UTF8

Write-Host "Sources scanned: $($sources.Count)"
Write-Host "Documents scanned: $docsScanned"
Write-Host "New source hits: $($hitRows.Count)"
Write-Host "Raw snapshots: $runRawDir"
Write-Host "Source dashboard: $(Join-Path $OutputDir 'source-dashboard.html')"
