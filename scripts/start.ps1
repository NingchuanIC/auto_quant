param(
    [string]$Python = '',
    [int]$Port = 8000
)
$ErrorActionPreference = 'Stop'
$project = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
if (-not $Python) {
    foreach ($candidate in @('.venv/Scripts/python.exe', '.conda-env/python.exe')) {
        $location = Join-Path $project $candidate
        if (Test-Path -LiteralPath $location) { $Python = $location; break }
    }
    if (-not $Python) { $Python = (Get-Command python -ErrorAction Stop).Source }
}
if (Test-Path -LiteralPath $Python) { $Python = (Resolve-Path -LiteralPath $Python).Path }
if (Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue) {
    throw "Port $Port is already in use. Keep the existing research service or choose -Port."
}
Push-Location (Join-Path $project 'backend')
try {
    & $Python -m uvicorn app.main:app --host 127.0.0.1 --port $Port --workers 1
    if ($LASTEXITCODE -ne 0) { throw "Backend exited with code $LASTEXITCODE" }
} finally { Pop-Location }
