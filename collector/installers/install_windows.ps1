param(
    [Parameter(Mandatory = $true)]
    [string]$DeviceId,

    [string]$Url = "http://127.0.0.1:8000",

    [ValidateRange(2, 300)]
    [int]$Interval = 5,

    [switch]$RegisterStartup
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$VenvDir = Join-Path $RepoRoot ".collector-venv"
$PythonExe = Join-Path $VenvDir "Scripts\python.exe"

if (-not (Test-Path $VenvDir)) {
    python -m venv $VenvDir
}

& $PythonExe -m pip install --upgrade pip
& $PythonExe -m pip install -r (Join-Path $RepoRoot "collector\requirements.txt")

Write-Host "Probing local hardware sensors..."
& $PythonExe -m collector probe

if ($RegisterStartup) {
    $TaskName = "FailureLensCollector"
    $ActionArgs = "-m collector run --device $DeviceId --url $Url --interval $Interval"
    $Action = New-ScheduledTaskAction -Execute $PythonExe -Argument $ActionArgs -WorkingDirectory $RepoRoot
    $Trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
    Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger -Description "FailureLens AI lightweight device telemetry collector" -Force | Out-Null
    Write-Host "Registered user-level scheduled task '$TaskName'. Set FAILURELENS_DEVICE_TOKEN in your user environment before logon."
}

Write-Host ""
Write-Host "Collector installed. Start it in PowerShell with:"
Write-Host "  `$env:FAILURELENS_DEVICE_TOKEN = '<your-device-token>'"
Write-Host "  `"$PythonExe`" -m collector run --device $DeviceId --url $Url --interval $Interval"
