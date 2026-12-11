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
    foreach ($processId in ($listener.OwningProcess | Sort-Object -Unique)) {
        Write-Host "Stopping process $processId listening on port $Port..."
        Stop-Process -Id $processId -Force -ErrorAction Stop
    }

    $deadline = (Get-Date).AddSeconds(5)
    do {
        Start-Sleep -Milliseconds 100
        $listener = Get-NetTCPConnection -State Listen -ErrorAction Stop |
            Where-Object { $_.LocalPort -eq $Port }
    } while ($listener -and (Get-Date) -lt $deadline)

    if ($listener) {
        throw "Port $Port is still in use after stopping the existing listener."
    }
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
