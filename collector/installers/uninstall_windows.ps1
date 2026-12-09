param(
    [string]$DeviceId = ""
)

$ErrorActionPreference = "Continue"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$VenvDir = Join-Path $RepoRoot ".collector-venv"
$PythonExe = Join-Path $VenvDir "Scripts\python.exe"

if ($DeviceId -and (Test-Path $PythonExe)) {
    & $PythonExe -m collector control --device $DeviceId stop 2>$null
}

$Task = Get-ScheduledTask -TaskName "FailureLensCollector" -ErrorAction SilentlyContinue
if ($Task) {
    Unregister-ScheduledTask -TaskName "FailureLensCollector" -Confirm:$false
    Write-Host "Removed scheduled task 'FailureLensCollector'."
}

if (Test-Path $VenvDir) {
    Remove-Item -Recurse -Force $VenvDir
    Write-Host "Removed $VenvDir."
}

Write-Host "FailureLens AI collector uninstalled. Local telemetry buffers under ~/.failurelens remain intact."
