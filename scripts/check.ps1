$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$pythonExe = Join-Path $projectRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $pythonExe)) { throw 'Run scripts/bootstrap.ps1 first.' }
Push-Location $projectRoot
try {
    & $pythonExe -m verimlops doctor
    if ($LASTEXITCODE -ne 0) { throw 'Environment checks failed.' }
    & $pythonExe -m pip check
    if ($LASTEXITCODE -ne 0) { throw 'Dependency compatibility check failed.' }
    & $pythonExe -m ruff check .
    if ($LASTEXITCODE -ne 0) { throw 'Lint checks failed.' }
    & $pythonExe -m ruff format --check .
    if ($LASTEXITCODE -ne 0) { throw 'Formatting checks failed.' }
    & $pythonExe -m mypy
    if ($LASTEXITCODE -ne 0) { throw 'Type checks failed.' }
    & $pythonExe scripts/validate_contracts.py
    if ($LASTEXITCODE -ne 0) { throw 'Contract export validation failed.' }
    & $pythonExe -m pytest -q
    if ($LASTEXITCODE -ne 0) { throw 'Automated tests failed.' }
    & $pythonExe scripts/storage_report.py
    if ($LASTEXITCODE -ne 0) { throw 'Storage check failed or was incomplete.' }
    Write-Output 'All local Member 1 checks passed.'
} finally {
    Pop-Location
}
