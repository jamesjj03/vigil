param(
    [string]$ConfigDir = (Join-Path $PSScriptRoot "..\config"),
    [string]$OutputDir = (Join-Path $PSScriptRoot "..\outputs"),
    [int]$TimeoutSec = 45,
    [string]$UserAgent = "VIGIL-local-intelligence/0.1"
)

$ErrorActionPreference = "Stop"

function Get-JsonUrl {
    param([string]$Url)
    if ($Url.Contains("?")) { return "$Url&f=pjson" }
    return "$Url`?f=pjson"
}

function Get-ServiceList {
    param([string]$RootUrl, [int]$TimeoutSec, [string]$UserAgent)
    $json = Invoke-RestMethod -Uri (Get-JsonUrl $RootUrl) -Headers @{ "User-Agent" = $UserAgent } -TimeoutSec $TimeoutSec
    $rows = New-Object System.Collections.Generic.List[object]
    foreach ($service in @($json.services)) {
        $serviceUrl = "$($RootUrl.TrimEnd('/'))/$($service.name)/$($service.type)"
        [void]$rows.Add([pscustomobject]@{
            service_name = $service.name
            service_type = $service.type
            service_url = $serviceUrl
        })
    }
    foreach ($folder in @($json.folders)) {
        if ([string]::IsNullOrWhiteSpace($folder) -or $folder -eq "System" -or $folder -eq "Utilities") { continue }
        try {
            $folderUrl = "$($RootUrl.TrimEnd('/'))/$folder"
            $folderJson = Invoke-RestMethod -Uri (Get-JsonUrl $folderUrl) -Headers @{ "User-Agent" = $UserAgent } -TimeoutSec $TimeoutSec
            foreach ($service in @($folderJson.services)) {
                $serviceUrl = "$($RootUrl.TrimEnd('/'))/$($service.name)/$($service.type)"
                [void]$rows.Add([pscustomobject]@{
                    service_name = $service.name
                    service_type = $service.type
                    service_url = $serviceUrl
                })
            }
        } catch {
            [void]$rows.Add([pscustomobject]@{
                service_name = $folder
                service_type = "folder_error"
                service_url = $_.Exception.Message
            })
        }
    }
    return $rows
}

$sourcesPath = Join-Path $ConfigDir "sources.csv"
if (-not (Test-Path $sourcesPath)) { throw "Missing source config: $sourcesPath" }
New-Item -ItemType Directory -Force -Path $OutputDir | Out-Null

$sources = @(Import-Csv $sourcesPath | Where-Object {
    $_.enabled -match "^(?i:true|1|yes)$" -and
    ($_.url -match "/rest/services/?$" -or $_.kind -eq "arcgis")
})

$serviceRows = New-Object System.Collections.Generic.List[object]
$layerRows = New-Object System.Collections.Generic.List[object]
$runRows = New-Object System.Collections.Generic.List[object]
$now = Get-Date

foreach ($source in $sources) {
    try {
        $serviceCandidates = New-Object System.Collections.Generic.List[object]
        if ($source.url -match "/rest/services/?$") {
            foreach ($service in @(Get-ServiceList $source.url $TimeoutSec $UserAgent)) {
                [void]$serviceCandidates.Add($service)
            }
        } else {
            [void]$serviceCandidates.Add([pscustomobject]@{
                service_name = $source.name
                service_type = if ($source.url -match "FeatureServer") { "FeatureServer" } else { "MapServer" }
                service_url = $source.url
            })
        }

        foreach ($service in $serviceCandidates) {
            [void]$serviceRows.Add([pscustomobject]@{
                discovered_at = $now.ToString("s")
                source_id = $source.source_id
                service_name = $service.service_name
                service_type = $service.service_type
                service_url = $service.service_url
            })

            if ($service.service_type -notin @("MapServer", "FeatureServer")) { continue }
            try {
                $metadata = Invoke-RestMethod -Uri (Get-JsonUrl $service.service_url) -Headers @{ "User-Agent" = $UserAgent } -TimeoutSec $TimeoutSec
                foreach ($layer in @($metadata.layers)) {
                    [void]$layerRows.Add([pscustomobject]@{
                        discovered_at = $now.ToString("s")
                        source_id = $source.source_id
                        service_name = $service.service_name
                        service_type = $service.service_type
                        layer_id = $layer.id
                        layer_name = $layer.name
                        layer_type = $layer.type
                        layer_url = "$($service.service_url)/$($layer.id)"
                    })
                }
                foreach ($table in @($metadata.tables)) {
                    [void]$layerRows.Add([pscustomobject]@{
                        discovered_at = $now.ToString("s")
                        source_id = $source.source_id
                        service_name = $service.service_name
                        service_type = $service.service_type
                        layer_id = $table.id
                        layer_name = $table.name
                        layer_type = "Table"
                        layer_url = "$($service.service_url)/$($table.id)"
                    })
                }
            } catch {
                [void]$runRows.Add([pscustomobject]@{
                    ran_at = $now.ToString("s")
                    source_id = $source.source_id
                    url = $service.service_url
                    status = "service_metadata_error"
                    message = $_.Exception.Message
                })
            }
        }

        [void]$runRows.Add([pscustomobject]@{
            ran_at = $now.ToString("s")
            source_id = $source.source_id
            url = $source.url
            status = "ok"
            message = "arcgis discovery complete"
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

$servicesPath = Join-Path $OutputDir "arcgis_services.csv"
$layersPath = Join-Path $OutputDir "arcgis_layers.csv"
$runsPath = Join-Path $OutputDir "arcgis_discovery_runs.csv"

$serviceHeaders = @("discovered_at","source_id","service_name","service_type","service_url")
$layerHeaders = @("discovered_at","source_id","service_name","service_type","layer_id","layer_name","layer_type","layer_url")
$runHeaders = @("ran_at","source_id","url","status","message")

if ($serviceRows.Count -gt 0) { $serviceRows | Select-Object $serviceHeaders | Export-Csv $servicesPath -NoTypeInformation } else { ($serviceHeaders -join ",") | Set-Content -Path $servicesPath -Encoding UTF8 }
if ($layerRows.Count -gt 0) { $layerRows | Select-Object $layerHeaders | Export-Csv $layersPath -NoTypeInformation } else { ($layerHeaders -join ",") | Set-Content -Path $layersPath -Encoding UTF8 }
if ($runRows.Count -gt 0) { $runRows | Select-Object $runHeaders | Export-Csv $runsPath -NoTypeInformation } else { ($runHeaders -join ",") | Set-Content -Path $runsPath -Encoding UTF8 }

Write-Host "ArcGIS services discovered: $($serviceRows.Count)"
Write-Host "ArcGIS layers discovered: $($layerRows.Count)"
Write-Host "Services CSV: $servicesPath"
Write-Host "Layers CSV: $layersPath"
