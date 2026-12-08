$ErrorActionPreference = "Stop"
$python = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"

if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw "Python environment not found. Run .\setup.ps1 first."
}

Push-Location $PSScriptRoot
try {
    Write-Host "Optional male voice: A.I.CHI MM 1.1 (411 MB download, 464 MB installed, including vocoder)."
    Write-Host "Credit A.I.CHI MM / Megamodel. The vocoder is non-commercial; read the included terms."
    & $python setup_voicebanks.py diffsinger-male
    if ($LASTEXITCODE -ne 0) {
        throw "A.I.CHI setup failed. See the error above. Run .\setup.ps1 first if dependencies are missing."
    }
}
finally {
    Pop-Location
}
