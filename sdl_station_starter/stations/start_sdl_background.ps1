# SDL Background Launcher
# Copy this file beside the Python entry-point script for each Station.
# For the SDL orchestrator, use the same file and change $TargetScript below.

$ErrorActionPreference = "Stop"

# ---------------------------------------------------------------------------
# CONFIGURATION
# ---------------------------------------------------------------------------

# Python entry point, relative to this .ps1 file.
# Examples:
#   "thorcam_station.py"
#   "sputter_station.py"
#   "..\..\orchestrator\main.py"
$TargetScript = "thorcam_station.py"

# Optional explicit Python executable. Leave blank to find .venv by searching
# this folder and its parent folders. A system Python can be set here instead.
$PythonExe = ""

# Launcher log. The Station should also maintain its own application log.
$LogDirectory = Join-Path $PSScriptRoot "logs"
$LogFile = Join-Path $LogDirectory "background_launcher.log"

# ---------------------------------------------------------------------------
# LAUNCH
# ---------------------------------------------------------------------------

try {
    if (-not (Test-Path -LiteralPath $LogDirectory)) {
        New-Item -ItemType Directory -Path $LogDirectory -Force | Out-Null
    }

    function Write-LauncherLog {
        param([string]$Message, [string]$Level = "INFO")
        $timestamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
        Add-Content -LiteralPath $LogFile -Value "[$timestamp] [$Level] $Message"
    }

    $scriptPath = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot $TargetScript))
    if (-not (Test-Path -LiteralPath $scriptPath -PathType Leaf)) {
        throw "Python entry-point not found: $scriptPath"
    }

    if ([string]::IsNullOrWhiteSpace($PythonExe)) {
        $searchDirectory = (Get-Item -LiteralPath $PSScriptRoot).FullName
        $PythonExe = $null

        while ($searchDirectory) {
            $candidate = Join-Path $searchDirectory ".venv\Scripts\python.exe"
            if (Test-Path -LiteralPath $candidate -PathType Leaf) {
                $PythonExe = $candidate
                break
            }

            $parent = Split-Path -Path $searchDirectory -Parent
            if ([string]::IsNullOrWhiteSpace($parent) -or $parent -eq $searchDirectory) {
                break
            }
            $searchDirectory = $parent
        }
    }

    if ([string]::IsNullOrWhiteSpace($PythonExe) -or
        -not (Test-Path -LiteralPath $PythonExe -PathType Leaf)) {
        throw "Python executable not found. Set `$PythonExe at the top of this file or place the project .venv in this folder or a parent folder."
    }

    Set-Location -LiteralPath (Split-Path -Path $scriptPath -Parent)

    Write-LauncherLog "Starting '$scriptPath' using '$PythonExe'."
    Write-LauncherLog "Working directory: $((Get-Location).Path)"

    # Run synchronously so Task Scheduler can monitor the Station process.
    # Task Scheduler should launch this PowerShell file with -WindowStyle Hidden.
    # Tkinter popups remain visible in the logged-in desktop session.
    & $PythonExe $scriptPath *>> $LogFile
    $exitCode = $LASTEXITCODE

    if ($exitCode -eq 0) {
        Write-LauncherLog "Process exited normally (exit code 0)."
    }
    else {
        Write-LauncherLog "Process exited with code $exitCode." "ERROR"
    }

    exit $exitCode
}
catch {
    try {
        if (-not (Test-Path -LiteralPath $LogDirectory)) {
            New-Item -ItemType Directory -Path $LogDirectory -Force | Out-Null
        }
        $timestamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
        Add-Content -LiteralPath $LogFile -Value "[$timestamp] [FATAL] $($_.Exception.Message)"
        Add-Content -LiteralPath $LogFile -Value $_.ScriptStackTrace
    }
    catch {
        # Let Task Scheduler capture the failure if logging is unavailable.
    }

    exit 1
}
