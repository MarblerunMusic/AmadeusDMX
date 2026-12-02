
# AmadeusDMX - Development Build & Launch

$ErrorActionPreference = "Stop"

# Find the project root (where this script lives)
$Root = $PSScriptRoot

$BuildScript = Join-Path $Root "windows\build.ps1"
$AppFolder = Join-Path $Root "windows\build\AmadeusDMX"
$AppExe = Join-Path $AppFolder "AmadeusDMX.exe"

Write-Host "`n======================================" -ForegroundColor Cyan
Write-Host "   AMADEUS DMX - DEVELOPMENT MODE" -ForegroundColor Cyan
Write-Host "======================================`n" -ForegroundColor Cyan

# Check required files
if (-not (Test-Path $BuildScript)) {
    throw "Windows build script not found!"
}

if (-not (Test-Path (Join-Path $Root ".venv\Scripts\python.exe"))) {
    throw "Python environment missing! Create .venv first."
}

# Close running instances before rebuilding
Write-Host "[1/3] Closing running Amadeus instances..." -ForegroundColor Yellow

Get-Process -Name "AmadeusDMX", "AmadeusLink" -ErrorAction SilentlyContinue |
    Stop-Process -Force

Start-Sleep -Seconds 2

# Build the Windows applications
Write-Host "`n[2/3] Building Amadeus DMX and Amadeus Link..." -ForegroundColor Yellow

Push-Location (Join-Path $Root "windows")

try {
    & $BuildScript

    if ($LASTEXITCODE -and $LASTEXITCODE -ne 0) {
        throw "Build failed with exit code $LASTEXITCODE"
    }
}
finally {
    Pop-Location
}

# Check that the executable exists
if (-not (Test-Path $AppExe)) {
    throw "Build finished but AmadeusDMX.exe was not found!"
}

# Launch the new application
Write-Host "`n[3/3] Launching updated Amadeus DMX..." -ForegroundColor Green

Start-Process -FilePath $AppExe -WorkingDirectory $AppFolder

Write-Host "`n======================================" -ForegroundColor Green
Write-Host "   BUILD SUCCESSFUL - APP LAUNCHED" -ForegroundColor Green
Write-Host "======================================`n" -ForegroundColor Green
