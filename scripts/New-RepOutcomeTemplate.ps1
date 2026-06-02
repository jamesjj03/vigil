param(
    [string]$OutputDir = (Join-Path $PSScriptRoot "..\outputs"),
    [string]$TemplatePath = (Join-Path $PSScriptRoot "..\outputs\rep_outcome_template.csv"),
    [int]$Top = 50
)

$ErrorActionPreference = "Stop"
New-Item -ItemType Directory -Force -Path $OutputDir | Out-Null

$scoresPath = Join-Path $OutputDir "turf_scores.csv"
$headers = @(
    "observed_at",
    "experiment_id",
    "address_id",
    "neighborhood",
    "provider",
    "rep",
    "team",
    "knock_window",
    "doors_knocked",
    "contacts",
    "pitches",
    "sales",
    "callbacks",
    "no_answer",
    "not_interested",
    "already_has_fiber",
    "renters",
    "access_issues",
    "hoa_issue",
    "notes"
)

if (Test-Path $scoresPath) {
    $rows = @(Import-Csv $scoresPath | Sort-Object {[double]$_.score} -Descending | Select-Object -First $Top | ForEach-Object {
        [pscustomobject]@{
            observed_at = ""
            experiment_id = ""
            address_id = $_.address_id
            neighborhood = $_.neighborhood
            provider = ""
            rep = ""
            team = ""
            knock_window = ""
            doors_knocked = ""
            contacts = ""
            pitches = ""
            sales = ""
            callbacks = ""
            no_answer = ""
            not_interested = ""
            already_has_fiber = ""
            renters = ""
            access_issues = ""
            hoa_issue = ""
            notes = "score=$($_.score); action=$($_.recommended_action)"
        }
    })
    $rows | Select-Object $headers | Export-Csv $TemplatePath -NoTypeInformation
} else {
    ($headers -join ",") | Set-Content -Path $TemplatePath -Encoding UTF8
}

Write-Host "Rep outcome template: $TemplatePath"
