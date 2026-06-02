param(
    [string]$InputPath = (Join-Path $PSScriptRoot "..\data\provider_exports"),
    [string]$AvailabilityCsv = (Join-Path $PSScriptRoot "..\data\availability_checks.csv"),
    [string]$CaptureCsv = (Join-Path $PSScriptRoot "..\data\provider_result_captures.csv"),
    [string]$OutputDir = (Join-Path $PSScriptRoot "..\outputs"),
    [string]$SummaryCsv = (Join-Path $PSScriptRoot "..\outputs\provider_result_import_summary.csv"),
    [switch]$AlsoReadCurrentBatches
)

$ErrorActionPreference = "Stop"

$scriptPath = Join-Path $PSScriptRoot "..\vigil\import_provider_results.py"
$args = @(
    $scriptPath,
    "--input", $InputPath,
    "--availability-csv", $AvailabilityCsv,
    "--capture-csv", $CaptureCsv,
    "--output-dir", $OutputDir,
    "--summary-csv", $SummaryCsv
)
if ($AlsoReadCurrentBatches) {
    $args += "--also-read-current-batches"
}

python @args
