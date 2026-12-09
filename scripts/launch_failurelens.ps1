$ErrorActionPreference = "Stop"

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$PythonExe = Join-Path $RepoRoot ".venv\Scripts\python.exe"
$Url = "http://127.0.0.1:8000/"
$EnvFile = Join-Path $RepoRoot ".env"
$EnvExample = Join-Path $RepoRoot ".env.example"
$QaDir = Join-Path $RepoRoot ".local-qa"
$PidFile = Join-Path $QaDir "server.pid"

if (-not (Test-Path $PythonExe)) {
    Write-Host "Virtual environment not found at $PythonExe" -ForegroundColor Red
    Read-Host "Press Enter to close"
    exit 1
}

if (-not (Test-Path $EnvFile) -and (Test-Path $EnvExample)) {
    Copy-Item $EnvExample $EnvFile
}

function Test-ServerReady {
    try {
        $resp = Invoke-WebRequest -UseBasicParsing -Uri $Url -TimeoutSec 2
        return $resp.StatusCode -eq 200
    } catch {
        return $false
    }
}

if (Test-ServerReady) {
    Write-Host "FailureLens AI is already running at $Url. Opening browser..."
    Start-Process $Url
    exit 0
}

Set-Location $RepoRoot
Write-Host "Checking database migrations..."
& $PythonExe manage.py migrate --noinput

if (-not (Test-Path $QaDir)) {
    New-Item -ItemType Directory -Path $QaDir | Out-Null
}

Write-Host "Starting FailureLens AI server at $Url ..."
$ServerCmd = "`$Host.UI.RawUI.WindowTitle = 'FailureLens AI Server'; Set-Location '$RepoRoot'; & '$PythonExe' manage.py runserver 127.0.0.1:8000"
$Proc = Start-Process -FilePath "powershell.exe" -ArgumentList "-NoExit", "-NoProfile", "-Command", $ServerCmd -WorkingDirectory $RepoRoot -PassThru
$Proc.Id | Set-Content -Path $PidFile -Encoding ascii

$Ready = $false
for ($i = 0; $i -lt 60; $i++) {
    if (Test-ServerReady) {
        $Ready = $true
        break
    }
    Start-Sleep -Milliseconds 500
}

if ($Ready) {
    Write-Host "FailureLens AI is live! Opening $Url ..."
    Start-Process $Url
} else {
    Write-Host "Server is still starting in the 'FailureLens AI Server' window. Check that window for details." -ForegroundColor Yellow
    Start-Process $Url
}
