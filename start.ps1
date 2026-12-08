param(
    [ValidateRange(1, 65535)]
    [int]$Port = 8766
)

$ErrorActionPreference = "Stop"
$python = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"

if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw "Python environment not found. Run .\setup.ps1 first."
}

$listener = Get-NetTCPConnection -State Listen -ErrorAction Stop |
    Where-Object { $_.LocalPort -eq $Port }
if ($listener) {
    throw "Port $Port is already in use. Stop the existing server or choose another port with .\start.ps1 -Port 8767."
}

Push-Location $PSScriptRoot
try {
    Write-Host "Starting Phrasing Lab at http://127.0.0.1:$Port/"
    Write-Host "Keep this window open. Press Ctrl+C here to stop the server."
    & $python (Join-Path $PSScriptRoot "app_server.py") --port $Port
    if ($LASTEXITCODE -ne 0) {
        throw "The server exited with code $LASTEXITCODE. See the error output above."
    }
}
finally {
    Pop-Location
}
