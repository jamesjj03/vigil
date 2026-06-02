param(
    [string]$Root = (Join-Path $PSScriptRoot ".."),
    [string]$Url = $env:SUPABASE_URL,
    [string]$ServiceRoleKey = $env:SUPABASE_SERVICE_ROLE_KEY,
    [int]$BatchSize = 500,
    [switch]$DryRun
)

$ErrorActionPreference = "Stop"

$scriptPath = Join-Path $PSScriptRoot "..\vigil\sync_supabase.py"
$args = @(
    $scriptPath,
    "--root", $Root,
    "--batch-size", $BatchSize
)
if (-not [string]::IsNullOrWhiteSpace($Url)) {
    $args += @("--url", $Url)
}
if (-not [string]::IsNullOrWhiteSpace($ServiceRoleKey)) {
    $args += @("--key", $ServiceRoleKey)
}
if ($DryRun) {
    $args += "--dry-run"
}

python @args
