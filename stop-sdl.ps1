# Stops only the SDL processes started by start-sdl.ps1.
$ErrorActionPreference = 'Continue'
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$PidDir = Join-Path $Root 'runtime\pids'
foreach ($name in @('frontend','backend')) {
    $pidFile = Join-Path $PidDir "$name.pid"
    if (-not (Test-Path $pidFile)) { continue }
    $rawPid = Get-Content $pidFile -ErrorAction SilentlyContinue | Select-Object -First 1
    $processId = 0
    if ([int]::TryParse([string]$rawPid, [ref]$processId)) {
        $proc = Get-Process -Id $processId -ErrorAction SilentlyContinue
        if ($proc) {
            & taskkill.exe /PID $processId /T /F | Out-Null
            Write-Host "$name stopped (PID $processId)."
        } else {
            Write-Host "$name was not running."
        }
    }
    Remove-Item $pidFile -Force -ErrorAction SilentlyContinue
}
