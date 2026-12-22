
param(
    [string]$StationScript = "thorcam_station.py"
)

Write-Host "Searching for running Station: $StationScript"

$processes = Get-CimInstance Win32_Process |
    Where-Object {
        $_.Name -match "^python(w)?\.exe$" -and
        $_.CommandLine -like "*$StationScript*"
    }

if (-not $processes) {
    Write-Host "Station is not running."
    exit 0
}

foreach ($process in $processes) {
    Write-Host "Stopping PID: $($process.ProcessId)"
    Stop-Process -Id $process.ProcessId -Force
}

Write-Host "Station stopped."
