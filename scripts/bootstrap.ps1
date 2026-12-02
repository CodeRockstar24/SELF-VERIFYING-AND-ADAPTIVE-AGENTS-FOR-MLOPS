$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$pythonExe = Join-Path $projectRoot '.venv\Scripts\python.exe'
Push-Location $projectRoot
try {
    if (-not (Test-Path -LiteralPath '.venv')) {
        py -3.14 -m venv .venv
        if ($LASTEXITCODE -ne 0) { throw 'Install Python 3.14 before creating the environment.' }
    }
    & $pythonExe -c 'import sys; sys.exit(0 if sys.version_info[:2] == (3, 14) else 1)'
    if ($LASTEXITCODE -ne 0) { throw 'The existing .venv is broken or uses another Python version.' }
    & $pythonExe -m pip install --no-cache-dir --only-binary=:all: -r requirements.lock.txt
    if ($LASTEXITCODE -ne 0) { throw 'Locked dependency installation failed.' }
    & $pythonExe -m pip install --no-cache-dir --no-build-isolation --no-deps -e .
    if ($LASTEXITCODE -ne 0) { throw 'Project installation failed.' }
    & (Join-Path $PSScriptRoot 'check.ps1')
} finally {
    Pop-Location
}
