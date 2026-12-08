$ErrorActionPreference = "Stop"
$python = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"

if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw "Python environment not found. Run .\setup.ps1 first."
}

Push-Location $PSScriptRoot
try {
    Write-Host "Optional female voice: LEONA beta (536 MB download, 578 MB installed)."
    Write-Host "Credit Lotte V. The bundled vocoder is non-commercial; read the included licences."
    & $python setup_voicebanks.py diffsinger-female
    if ($LASTEXITCODE -ne 0) {
        throw "LEONA setup failed. See the error above. Run .\setup.ps1 first if dependencies are missing."
    }
}
finally {
    Pop-Location
}
