# Starts the SDL Control Center API and frontend without opening terminal windows.
# Run this script from the extracted project folder.
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Backend = Join-Path $Root 'backend'
$Frontend = Join-Path $Root 'frontend'
$Runtime = Join-Path $Root 'runtime'
$Logs = Join-Path $Runtime 'logs'
New-Item -ItemType Directory -Force -Path $Logs | Out-Null

$Python = Join-Path $Backend '.venv\Scripts\python.exe'
$Vite = Join-Path $Frontend 'node_modules\vite\bin\vite.js'
$NodeCommand = Get-Command node.exe -ErrorAction SilentlyContinue

if (-not (Test-Path $Python)) { throw "Backend virtual environment not found: $Python. Follow backend setup in README first." }
if (-not $NodeCommand) { throw 'node.exe was not found. Install Node.js and reopen PowerShell.' }
if (-not (Test-Path $Vite)) { throw "Frontend dependencies not found: $Vite. Run npm install in the frontend folder." }
if (-not (Test-Path (Join-Path $Frontend 'dist\index.html'))) { throw 'Frontend production build not found. Run .\build-sdl.ps1 first.' }

# Avoid starting duplicate copies when this script is run more than once.
$PidDir = Join-Path $Runtime 'pids'
New-Item -ItemType Directory -Force -Path $PidDir | Out-Null
foreach ($name in @('backend','frontend')) {
    $pidFile = Join-Path $PidDir "$name.pid"
    if (Test-Path $pidFile) {
        $oldPid = Get-Content $pidFile -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($oldPid -and (Get-Process -Id ([int]$oldPid) -ErrorAction SilentlyContinue)) {
            Write-Host "$name already appears to be running (PID $oldPid)."
            continue
        }
        Remove-Item $pidFile -Force -ErrorAction SilentlyContinue
    }
}

$backendPidFile = Join-Path $PidDir 'backend.pid'
if (-not (Test-Path $backendPidFile)) {
    $p = Start-Process -FilePath $Python -ArgumentList @('-m','uvicorn','app.main:app','--host','0.0.0.0','--port','8000') -WorkingDirectory $Backend -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $Logs 'backend.out.log') -RedirectStandardError (Join-Path $Logs 'backend.err.log')
    Set-Content -Path $backendPidFile -Value $p.Id
    Write-Host "Backend started (PID $($p.Id))."
}

$frontendPidFile = Join-Path $PidDir 'frontend.pid'
if (-not (Test-Path $frontendPidFile)) {
    $node = $NodeCommand.Source
    $p = Start-Process -FilePath $node -ArgumentList @($Vite,'preview','--host','0.0.0.0','--port','5173') -WorkingDirectory $Frontend -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $Logs 'frontend.out.log') -RedirectStandardError (Join-Path $Logs 'frontend.err.log')
    Set-Content -Path $frontendPidFile -Value $p.Id
    Write-Host "Frontend started (PID $($p.Id))."
}

Write-Host ''
Write-Host 'SDL Control Center is starting in the background.'
Write-Host 'Open http://localhost:5173'
Write-Host 'API health: http://localhost:8000/api/v1/health'
Write-Host "Logs: $Logs"
