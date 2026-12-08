$ErrorActionPreference = "Stop"

Push-Location $PSScriptRoot
try {
    $python = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
    if (-not (Test-Path $python)) {
        & py -3.12 -m venv .venv
        if ($LASTEXITCODE -ne 0) { throw "Creating the Python 3.12 environment failed." }
    }

    & $python -m pip install -r requirements.txt
    if ($LASTEXITCODE -ne 0) { throw "Installing Python dependencies failed." }

    & $python setup_voicebanks.py
    if ($LASTEXITCODE -ne 0) { throw "Downloading the Piper voice failed. Re-run setup.ps1 to retry." }

    & $python -c "from engines.engine_phonon_tts import create; engine = create(); engine.load(); print('Piper loaded successfully.')"
    if ($LASTEXITCODE -ne 0) { throw "Piper could not load its voice." }

    Write-Host 'Setup complete. Start the app: .\.venv\Scripts\python.exe app_server.py'
}
finally {
    Pop-Location
}
