
$ErrorActionPreference = "Stop"

$run = ".\runs\zindi-first-release"
$checkpoint = Join-Path $run "checkpoint-telemetry-v2-recovered-69.json"
$output = Join-Path $run "submission.md"

$maxBatches = 5
$batchSize = 25

$env:CIVIC_ENABLE_RASTER = "1"
$env:CIVIC_ENABLE_OCR = "1"

for ($i = 1; $i -le $maxBatches; $i++) {

    $state = Get-Content $checkpoint -Raw -Encoding UTF8 |
        ConvertFrom-Json

    $completed = @($state.records.PSObject.Properties).Count

    if ($completed -ge 600) {
        Write-Host "COMPLETE: 600/600"
        break
    }

    if ($state.status -notin @("PAUSED", "COMPLETE")) {
        throw "Checkpoint not safely resumable: $($state.status)"
    }

    # Back up before every batch, without overwriting.
    $backup = Join-Path $run (
        "checkpoint-before-{0:D3}.json" -f $completed
    )

    Copy-Item $checkpoint $backup -ErrorAction Stop

    Write-Host ""
    Write-Host "BATCH $i/$maxBatches"
    Write-Host "Starting from $completed/600"

    & .\.venv\Scripts\python.exe competition_runner.py `
        --data .\data `
        --split Test `
        --live `
        --allow-test-inference `
        --checkpoint $checkpoint `
        --output $output `
        --resume `
        --max-questions $batchSize `
        --timeout 90

    $exitCode = $LASTEXITCODE

    if ($exitCode -ne 0) {
        Write-Warning "Runner stopped: exit code $exitCode"
        Write-Warning "Do not resume automatically."
        exit $exitCode
    }

    $next = Get-Content $checkpoint -Raw -Encoding UTF8 |
        ConvertFrom-Json

    $newCompleted = @(
        $next.records.PSObject.Properties
    ).Count

    if ($newCompleted -le $completed) {
        throw "No progress: checkpoint unchanged"
    }

    if ($next.status -notin @("PAUSED", "COMPLETE")) {
        throw "Unexpected checkpoint status: $($next.status)"
    }

    Write-Host "Saved: $newCompleted/600"

    if ($newCompleted -ge 600) {
        if (!(Test-Path $output)) {
            throw "600 records but submission export missing"
        }
        Write-Host "FULL RUN COMPLETE"
        break
    }
}

Write-Host "AUTOMATION STOPPED AT BATCH BOUNDARY"
