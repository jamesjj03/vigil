param(
    [string]$ConfigDir = (Join-Path $PSScriptRoot "..\config"),
    [string]$DataDir = (Join-Path $PSScriptRoot "..\data"),
    [string]$OutputDir = (Join-Path $PSScriptRoot "..\outputs"),
    [int]$MaxAddresses = 5000
)

$ErrorActionPreference = "Stop"

function Escape-Html {
    param([string]$Text)
    return [System.Net.WebUtility]::HtmlEncode($Text)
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

$providersPath = Join-Path $ConfigDir "providers.csv"
$addressesPath = Join-Path $DataDir "addresses.csv"
if (-not (Test-Path $providersPath)) { throw "Missing providers file: $providersPath" }
if (-not (Test-Path $addressesPath)) { throw "Missing addresses file: $addressesPath" }

New-Item -ItemType Directory -Force -Path $OutputDir | Out-Null

$providers = Import-Csv $providersPath | Where-Object { $_.enabled -match "^(?i:true|1|yes)$" }
$addresses = Import-Csv $addressesPath |
    Where-Object { $_.address_id } |
    Select-Object -First $MaxAddresses
$now = Get-Date

$rows = New-Object System.Collections.Generic.List[object]
foreach ($address in $addresses) {
    foreach ($provider in $providers) {
        $url = Apply-Template $provider.check_url_template $address
        [void]$rows.Add([pscustomobject]@{
            generated_at = $now.ToString("s")
            address_id = $address.address_id
            address = $address.address
            city = $address.city
            state = $address.state
            zip = $address.zip
            neighborhood = $address.neighborhood
            provider_id = $provider.provider_id
            provider = $provider.name
            check_url = $url
            result_status = ""
            result_notes = ""
        })
    }
}

$queuePath = Join-Path $OutputDir "availability_check_queue.csv"
$rows | Export-Csv $queuePath -NoTypeInformation

$items = New-Object System.Collections.Generic.List[string]
foreach ($row in $rows) {
    $addr = Escape-Html "$($row.address), $($row.city), $($row.state) $($row.zip)"
    $provider = Escape-Html $row.provider
    $url = Escape-Html $row.check_url
    [void]$items.Add(@"
<tr>
  <td>$($row.address_id)</td>
  <td>$addr</td>
  <td>$provider</td>
  <td><a href="$url" target="_blank" rel="noreferrer">Open</a></td>
  <td></td>
  <td></td>
</tr>
"@)
}

$html = @"
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>VIGIL Availability Queue</title>
  <style>
    body { margin: 0; padding: 24px; background: #0b1110; color: #e8efec; font-family: Arial, Helvetica, sans-serif; }
    h1 { margin: 0 0 6px; font-size: 24px; }
    p { margin: 0 0 18px; color: #91a39d; }
    table { width: 100%; border-collapse: collapse; background: #111a18; }
    th, td { padding: 10px; border-bottom: 1px solid #243532; text-align: left; font-size: 13px; }
    th { color: #9fb2ac; font-size: 12px; text-transform: uppercase; }
    a { color: #3be0aa; }
  </style>
</head>
<body>
  <h1>VIGIL Availability Queue</h1>
  <p>Open provider links, check the address, then copy results into data/availability_checks.csv.</p>
  <table>
    <thead>
      <tr>
        <th>Address ID</th>
        <th>Address</th>
        <th>Provider</th>
        <th>Check</th>
        <th>Status</th>
        <th>Notes</th>
      </tr>
    </thead>
    <tbody>
      $($items -join "`n")
    </tbody>
  </table>
</body>
</html>
"@

$htmlPath = Join-Path $OutputDir "availability-checker.html"
Set-Content -Path $htmlPath -Value $html -Encoding UTF8

Write-Host "Availability queue rows: $($rows.Count)"
Write-Host "Queue CSV: $queuePath"
Write-Host "Checker HTML: $htmlPath"
