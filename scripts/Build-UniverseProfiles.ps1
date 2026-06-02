param(
    [string]$DataDir = (Join-Path $PSScriptRoot "..\data"),
    [string]$OutputDir = (Join-Path $PSScriptRoot "..\outputs"),
    [string]$DbPath = (Join-Path $PSScriptRoot "..\data\vigil.db"),
    [int]$MaxProfiles = 120000
)

$ErrorActionPreference = "Stop"

$scriptPath = Join-Path $PSScriptRoot "..\vigil\build_universe_profiles.py"
$args = @(
    $scriptPath,
    "--data-dir", $DataDir,
    "--output-dir", $OutputDir,
    "--db-path", $DbPath,
    "--max-profiles", $MaxProfiles
)

python @args
