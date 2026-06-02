param(
    [string]$ConfigDir = (Join-Path $PSScriptRoot "..\config"),
    [string]$DataDir = (Join-Path $PSScriptRoot "..\data"),
    [string]$OutputDir = (Join-Path $PSScriptRoot "..\outputs"),
    [int]$RequestTimeoutSec = 8,
    [int]$MaxDocs = 30,
    [int]$MaxLinksPerSource = 6,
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

function ConvertFrom-HtmlText {
    param([string]$Html)
    $clean = [regex]::Replace($Html, "(?is)<script\b.*?</script>", " ")
    $clean = [regex]::Replace($clean, "(?is)<style\b.*?</style>", " ")
    $clean = [regex]::Replace($clean, "(?is)<[^>]+>", " ")
    $clean = [System.Net.WebUtility]::HtmlDecode($clean)
    return [regex]::Replace($clean, "\s+", " ").Trim()
}

function Resolve-LinkUrl {
    param([string]$BaseUrl, [string]$Href)
    if ([string]::IsNullOrWhiteSpace($Href) -or $Href.StartsWith("#")) { return $null }
    try { return ([System.Uri]::new([System.Uri]$BaseUrl, $Href)).AbsoluteUri } catch { return $null }
}

function Get-HtmlLinks {
    param([string]$BaseUrl, [string]$Html)
    $links = New-Object System.Collections.Generic.List[object]
    $pattern = "(?is)<a\b[^>]*href\s*=\s*[""'](?<href>[^""']+)[""'][^>]*>(?<text>.*?)</a>"
    foreach ($match in [regex]::Matches($Html, $pattern)) {
        $url = Resolve-LinkUrl $BaseUrl $match.Groups["href"].Value
        if (-not $url) { continue }
        [void]$links.Add([pscustomobject]@{
            url = $url
            text = ConvertFrom-HtmlText $match.Groups["text"].Value
        })
    }
    return $links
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
        $start = [Math]::Max($index - 110, 0)
        $length = [Math]::Min(260, $Text.Length - $start)
        $snippet = [regex]::Replace($Text.Substring($start, $length), "\s+", " ").Trim()
        [void]$hits.Add([pscustomobject]@{
            keyword = $keyword.keyword
            signal_type = $keyword.signal_type
            strength = if ($keyword.strength) { [double]$keyword.strength } else { 2.0 }
            snippet = $snippet
        })
    }
    return $hits
}

function Find-Neighborhood {
    param([string]$Text, [array]$Terms)
    $lower = $Text.ToLowerInvariant()
    foreach ($term in $Terms) {
        if ($term.term -and $lower.Contains($term.term.ToLowerInvariant())) { return $term.neighborhood }
    }
    return ""
}

function Add-Hit {
    param(
        [System.Collections.Generic.List[object]]$Rows,
        [hashtable]$Known,
        [datetime]$Now,
        [object]$Source,
        [string]$Url,
        [string]$Title,
        [object]$Hit,
        [string]$Neighborhood
    )
    $hash = Get-ContentHash "$($Source.source_id)|$Url|$($Hit.keyword)|$($Hit.snippet)"
    if ($Known.ContainsKey($hash)) { return }
    $Known[$hash] = $true
    $base = if ($Source.base_strength) { [double]$Source.base_strength } else { 1.0 }
    [void]$Rows.Add([pscustomobject]@{
        observed_at = $Now.ToString("s")
        source_id = $Source.source_id
        source_name = $Source.name
        url = $Url
        content_hash = $hash
        signal_type = $Hit.signal_type
        strength = [Math]::Min([Math]::Max([double]$Hit.strength, $base), 5.0)
        neighborhood = $Neighborhood
        keyword = $Hit.keyword
        title = $Title
        snippet = $Hit.snippet
        raw_path = ""
        lat = ""
        lon = ""
        status = "new"
    })
}

function Add-Run {
    param([System.Collections.Generic.List[object]]$Rows, [datetime]$Now, [object]$Source, [string]$Url, [string]$Status, [string]$Message)
    [void]$Rows.Add([pscustomobject]@{
        ran_at = $Now.ToString("s")
        source_id = $Source.source_id
        url = $Url
        status = $Status
        message = $Message
    })
}

$sourcesPath = Join-Path $ConfigDir "sources.csv"
$keywordsPath = Join-Path $ConfigDir "keywords.csv"
$neighborhoodsPath = Join-Path $ConfigDir "neighborhood_terms.csv"
if (-not (Test-Path $sourcesPath)) { throw "Missing sources config: $sourcesPath" }
if (-not (Test-Path $keywordsPath)) { throw "Missing keywords config: $keywordsPath" }

New-Item -ItemType Directory -Force -Path $DataDir, $OutputDir | Out-Null

$sources = @(Import-Csv $sourcesPath | Where-Object { $_.enabled -match "^(?i:true|1|yes)$" })
$keywords = @(Import-Csv $keywordsPath)
$neighborhoodTerms = if (Test-Path $neighborhoodsPath) { @(Import-Csv $neighborhoodsPath) } else { @() }
$now = Get-Date
$hitRows = New-Object System.Collections.Generic.List[object]
$runRows = New-Object System.Collections.Generic.List[object]
$known = @{}
$docs = 0

foreach ($source in $sources) {
    if ($docs -ge $MaxDocs) { break }
    $kind = ([string]$source.kind).ToLowerInvariant()
    $baseStrength = if ($source.base_strength) { [double]$source.base_strength } else { 1.0 }
    try {
        if ($kind -eq "arcgis") {
            $metaUrl = if ($source.url.Contains("?")) { "$($source.url)&f=pjson" } else { "$($source.url)?f=pjson" }
            $metadata = Invoke-RestMethod -Uri $metaUrl -Headers @{ "User-Agent" = $UserAgent } -TimeoutSec $RequestTimeoutSec
            $text = $metadata | ConvertTo-Json -Depth 8
            $title = if ($metadata.mapName) { $metadata.mapName } elseif ($metadata.name) { $metadata.name } else { $source.name }
            $neighborhood = Find-Neighborhood "$title $text $($source.url)" $neighborhoodTerms
            foreach ($hit in (Get-KeywordHits $text $keywords)) {
                Add-Hit $hitRows $known $now $source $metaUrl $title $hit $neighborhood
            }
            $genericHit = [pscustomobject]@{
                keyword = "arcgis"
                signal_type = $source.signal_type
                strength = $baseStrength
                snippet = "Public ArcGIS service reachable: $title"
            }
            Add-Hit $hitRows $known $now $source $source.url $title $genericHit $neighborhood
            Add-Run $runRows $now $source $source.url "ok" "arcgis metadata scanned"
            $docs += 1
            continue
        }

        $response = Invoke-WebRequest -Uri $source.url -UseBasicParsing -Headers @{ "User-Agent" = $UserAgent } -TimeoutSec $RequestTimeoutSec
        $html = [string]$response.Content
        $text = ConvertFrom-HtmlText $html
        $title = $source.name
        $neighborhood = Find-Neighborhood "$title $($source.url) $text" $neighborhoodTerms
        foreach ($hit in (Get-KeywordHits "$title $($source.url) $text" $keywords)) {
            Add-Hit $hitRows $known $now $source $source.url $title $hit $neighborhood
        }
        $docs += 1

        if ($source.crawl_links -match "^(?i:true|1|yes)$") {
            $include = if ($source.include_regex) { [regex]$source.include_regex } else { $null }
            $exclude = if ($source.exclude_regex) { [regex]$source.exclude_regex } else { $null }
            $links = New-Object System.Collections.Generic.List[object]
            foreach ($link in (Get-HtmlLinks $source.url $html)) {
                $haystack = "$($link.url) $($link.text)"
                if ($include -and -not $include.IsMatch($haystack)) { continue }
                if ($exclude -and $exclude.IsMatch($haystack)) { continue }
                [void]$links.Add($link)
            }
            foreach ($link in ($links | Select-Object -First $MaxLinksPerSource)) {
                if ($docs -ge $MaxDocs) { break }
                $linkText = "$($link.text) $($link.url)"
                $childTitle = if ($link.text) { $link.text } else { $link.url }
                $childNeighborhood = Find-Neighborhood $linkText $neighborhoodTerms
                foreach ($hit in (Get-KeywordHits $linkText $keywords)) {
                    Add-Hit $hitRows $known $now $source $link.url $childTitle $hit $childNeighborhood
                }
                $docs += 1
            }
        }
        Add-Run $runRows $now $source $source.url "ok" "fast source scan complete"
    } catch {
        Add-Run $runRows $now $source $source.url "error" $_.Exception.Message
    }
}

$headers = @("observed_at","source_id","source_name","url","content_hash","signal_type","strength","neighborhood","keyword","title","snippet","raw_path","lat","lon","status")
$sourceHitsPath = Join-Path $DataDir "source_hits.csv"
$all = New-Object System.Collections.Generic.List[object]
$seenAll = @{}
if (Test-Path $sourceHitsPath) {
    foreach ($row in @(Import-Csv $sourceHitsPath)) {
        $key = if ($row.content_hash) { $row.content_hash } else { "$($row.source_id)|$($row.url)|$($row.keyword)|$($row.snippet)" }
        if ($seenAll.ContainsKey($key)) { continue }
        $seenAll[$key] = $true
        [void]$all.Add($row)
    }
}
foreach ($row in $hitRows) {
    $key = if ($row.content_hash) { $row.content_hash } else { "$($row.source_id)|$($row.url)|$($row.keyword)|$($row.snippet)" }
    if ($seenAll.ContainsKey($key)) { continue }
    $seenAll[$key] = $true
    [void]$all.Add($row)
}
if ($all.Count -gt 0) { $all | Select-Object $headers | Export-Csv $sourceHitsPath -NoTypeInformation }
else { ($headers -join ",") | Set-Content -Path $sourceHitsPath -Encoding UTF8 }

$latestPath = Join-Path $OutputDir "latest_source_hits.csv"
if ($hitRows.Count -gt 0) { $hitRows | Select-Object $headers | Export-Csv $latestPath -NoTypeInformation }
else { ($headers -join ",") | Set-Content -Path $latestPath -Encoding UTF8 }

$runHeaders = @("ran_at","source_id","url","status","message")
$runLogPath = Join-Path $OutputDir "source_runs.csv"
if ($runRows.Count -gt 0) { $runRows | Select-Object $runHeaders | Export-Csv $runLogPath -NoTypeInformation }
else { ($runHeaders -join ",") | Set-Content -Path $runLogPath -Encoding UTF8 }

$table = New-Object System.Collections.Generic.List[string]
foreach ($hit in ($hitRows | Select-Object -First 200)) {
    [void]$table.Add("<tr><td>$([System.Net.WebUtility]::HtmlEncode($hit.source_name))</td><td>$([System.Net.WebUtility]::HtmlEncode($hit.signal_type))</td><td>$($hit.strength)</td><td><a href=""$([System.Net.WebUtility]::HtmlEncode($hit.url))"">$([System.Net.WebUtility]::HtmlEncode($hit.title))</a><div>$([System.Net.WebUtility]::HtmlEncode($hit.snippet))</div></td></tr>")
}

$html = @"
<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>VIGIL Source Dashboard</title>
<style>body{margin:0;padding:24px;background:#0b1110;color:#e8efec;font-family:Arial,sans-serif}p{color:#91a39d}table{width:100%;border-collapse:collapse;background:#111a18}th,td{padding:10px;border-bottom:1px solid #243532;text-align:left;vertical-align:top;font-size:13px}th{color:#9fb2ac;text-transform:uppercase;font-size:12px}a{color:#3be0aa}td div{color:#91a39d;margin-top:4px}</style></head>
<body><h1>VIGIL Source Dashboard</h1><p>Fast scan generated $($hitRows.Count) hits across $docs bounded documents/links.</p><table><thead><tr><th>Source</th><th>Signal</th><th>Strength</th><th>Evidence</th></tr></thead><tbody>$($table -join "`n")</tbody></table></body></html>
"@
Set-Content -Path (Join-Path $OutputDir "source-dashboard.html") -Value $html -Encoding UTF8

Write-Host "Fast source scan docs: $docs"
Write-Host "Fast source hits: $($hitRows.Count)"
Write-Host "Source hit CSV: $latestPath"
