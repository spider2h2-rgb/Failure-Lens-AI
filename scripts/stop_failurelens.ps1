$ErrorActionPreference = "Continue"

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$PidFile = Join-Path $RepoRoot ".local-qa\server.pid"

if (Test-Path $PidFile) {
    $PidText = (Get-Content $PidFile -Raw).Trim()
    if ($PidText -match '^\d+$') {
        $ProcId = [int]$PidText
        $Proc = Get-Process -Id $ProcId -ErrorAction SilentlyContinue
        if ($Proc) {
            Stop-Process -Id $ProcId -Force
            Write-Host "Stopped FailureLens AI server launcher window (PID $ProcId)."
        }
    }
    Remove-Item $PidFile -Force -ErrorAction SilentlyContinue
}

Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
    $_.CommandLine -match 'manage\.py runserver 127\.0\.0\.1:8000'
} | ForEach-Object {
    Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
    Write-Host "Stopped Django runserver process (PID $($_.ProcessId))."
}

Write-Host "FailureLens AI stopped."
