
# ============================================================
# SDL Shared Folder Diagnostic
# ============================================================

# CHANGE THIS to your actual shared folder UNC path
$Share = '\\argos.storage.uu.se\MyGroups$\Bronze\SOL_SDL'

$MachineID = $env:COMPUTERNAME
$TestFolder = Join-Path $Share "diagnostics\$MachineID"
$TestFile = Join-Path $TestFolder "write_test.txt"
$TempFile = Join-Path $TestFolder "rename_test.tmp"
$FinalFile = Join-Path $TestFolder "rename_test.txt"

Write-Host "`n======================================" -ForegroundColor Cyan
Write-Host " SDL SHARED FOLDER DIAGNOSTIC"
Write-Host "======================================"

Write-Host "`nWindows user: $env:USERDOMAIN\$env:USERNAME"
Write-Host "Computer:     $MachineID"
Write-Host "Share path:   $Share"

# 1. Check network path
Write-Host "`n[1] Checking shared folder..." -ForegroundColor Yellow

if (Test-Path -LiteralPath $Share) {
    Write-Host "PASS: Shared folder is reachable." -ForegroundColor Green
} else {
    Write-Host "FAIL: Shared folder is NOT reachable." -ForegroundColor Red
    Write-Host "Check server name, network connection and permissions."
    exit 1
}

# 2. Check directory creation
Write-Host "`n[2] Checking directory creation..." -ForegroundColor Yellow

try {
    New-Item -ItemType Directory -Force -Path $TestFolder -ErrorAction Stop | Out-Null
    Write-Host "PASS: Can create directories." -ForegroundColor Green
} catch {
    Write-Host "FAIL: Cannot create directory." -ForegroundColor Red
    Write-Host $_.Exception.Message
    exit 1
}

# 3. Check file writing
Write-Host "`n[3] Checking file writing..." -ForegroundColor Yellow

try {
    $Content = "SDL diagnostic test - $(Get-Date -Format o)"
    Set-Content -LiteralPath $TestFile -Value $Content -ErrorAction Stop
    Write-Host "PASS: Can write files." -ForegroundColor Green
} catch {
    Write-Host "FAIL: Cannot write files." -ForegroundColor Red
    Write-Host $_.Exception.Message
    exit 1
}

# 4. Check file reading
Write-Host "`n[4] Checking file reading..." -ForegroundColor Yellow

try {
    $ReadContent = Get-Content -LiteralPath $TestFile -Raw -ErrorAction Stop
    Write-Host "PASS: Can read files." -ForegroundColor Green
    Write-Host "Content: $ReadContent"
} catch {
    Write-Host "FAIL: Cannot read files." -ForegroundColor Red
    Write-Host $_.Exception.Message
    exit 1
}

# 5. Check rename operation (used by atomic writes)
Write-Host "`n[5] Checking file rename..." -ForegroundColor Yellow

try {
    Set-Content -LiteralPath $TempFile -Value "Rename test" -ErrorAction Stop
    Move-Item -LiteralPath $TempFile -Destination $FinalFile -Force -ErrorAction Stop
    Write-Host "PASS: File rename works." -ForegroundColor Green
} catch {
    Write-Host "FAIL: File rename failed." -ForegroundColor Red
    Write-Host $_.Exception.Message
    exit 1
}

Write-Host "`n======================================" -ForegroundColor Green
Write-Host " ALL SHARE TESTS PASSED"
Write-Host "======================================"

Write-Host "`nDiagnostic folder: $TestFolder"
Write-Host "You can delete this folder after testing."
