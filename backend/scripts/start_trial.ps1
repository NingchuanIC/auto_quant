param(
    [string]$Python = '',
    [string]$Cloudflared = '',
    [string]$CloudflaredSha256 = '2493DBC168923BB3E59E5E7716F71DECED92992EEA9ACD6E9D74F84AC7751343'
)
$ErrorActionPreference = 'Stop'
$project = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
if (-not $Python) {
    foreach ($candidate in @('.venv/Scripts/python.exe', '.conda-env/python.exe')) {
        $location = Join-Path $project $candidate
        if (Test-Path -LiteralPath $location) { $Python = $location; break }
    }
    if (-not $Python) { $Python = (Get-Command python -ErrorAction Stop).Source }
}
if (Test-Path -LiteralPath $Python) { $Python = (Resolve-Path -LiteralPath $Python).Path }
Push-Location (Join-Path $project 'backend')
try {
    $stateRoot = & $Python -c 'from app.core.config import STATE_ROOT; print(STATE_ROOT)'
    if ($LASTEXITCODE -ne 0) { throw 'Unable to read application configuration.' }
} finally { Pop-Location }
$trialRoot = Join-Path $stateRoot 'trial'
$binary = if ($Cloudflared) { (Resolve-Path -LiteralPath $Cloudflared).Path } else { Join-Path $project 'cache/trial-tools/cloudflared-2026.10.7.exe' }
$expectedHash = $CloudflaredSha256
if (Get-NetTCPConnection -State Listen -LocalPort 8000 -ErrorAction SilentlyContinue) {
    throw 'Port 8000 is in use. Preserve the existing service and its research; do not start the trial.'
}
if (-not (Test-Path -LiteralPath (Join-Path $trialRoot 'users.json'))) { throw 'Create a trial account first with backend/scripts/trial_user.py.' }
$accounts = Get-Content -LiteralPath (Join-Path $trialRoot 'users.json') -Raw | ConvertFrom-Json
if (@($accounts.PSObject.Properties).Count -lt 1) { throw 'No trial account is configured.' }
if (-not (Test-Path -LiteralPath $binary)) { throw 'Verified cloudflared executable is missing.' }
if ((Get-FileHash -LiteralPath $binary -Algorithm SHA256).Hash -ne $expectedHash) { throw 'cloudflared checksum mismatch; refusing to start.' }
$runtime = Join-Path $trialRoot 'runtime'
New-Item -ItemType Directory -Force -Path $runtime | Out-Null
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss-fff'
$backendOut = Join-Path $runtime "backend-$stamp.out.log"
$backendErr = Join-Path $runtime "backend-$stamp.err.log"
$tunnelOut = Join-Path $runtime "tunnel-$stamp.out.log"
$tunnelErr = Join-Path $runtime "tunnel-$stamp.err.log"
$oldMode = $env:QUANT_TRIAL_MODE
$oldOmp = $env:OMP_NUM_THREADS
$oldBlas = $env:OPENBLAS_NUM_THREADS
$oldMkl = $env:MKL_NUM_THREADS
$backend = $null
$tunnel = $null
try {
    $env:QUANT_TRIAL_MODE = '1'
    $env:OMP_NUM_THREADS = '2'
    $env:OPENBLAS_NUM_THREADS = '2'
    $env:MKL_NUM_THREADS = '2'
    $backend = Start-Process -FilePath $Python -ArgumentList '-m','uvicorn','app.main:app','--host','127.0.0.1','--port','8000','--workers','1' -WorkingDirectory (Join-Path $project 'backend') -WindowStyle Hidden -RedirectStandardOutput $backendOut -RedirectStandardError $backendErr -PassThru
    $ready = $false
    for ($i = 0; $i -lt 40; $i++) {
        Start-Sleep -Milliseconds 500
        if ($backend.HasExited) { throw "Trial backend exited. Check $backendErr" }
        $listen = Get-NetTCPConnection -State Listen -LocalPort 8000 -ErrorAction SilentlyContinue
        if ($listen -and $listen.OwningProcess -eq $backend.Id) { $ready = $true; break }
    }
    if (-not $ready) { throw 'Trial backend did not start or another process owns port 8000.' }
    try { Invoke-WebRequest -Uri 'http://127.0.0.1:8000/api/runs' -TimeoutSec 5 | Out-Null; throw 'Unauthenticated API unexpectedly accessible.' }
    catch {
        if (-not $_.Exception.Response -or [int]$_.Exception.Response.StatusCode -ne 401) { throw }
    }
    $page = Invoke-WebRequest -Uri 'http://127.0.0.1:8000/' -TimeoutSec 5
    if ($page.Content -notmatch '登录工作台') { throw 'Login page verification failed.' }
    $tunnel = Start-Process -FilePath $binary -ArgumentList '--no-autoupdate','tunnel','--url','http://127.0.0.1:8000' -WorkingDirectory $project -WindowStyle Hidden -RedirectStandardOutput $tunnelOut -RedirectStandardError $tunnelErr -PassThru
    $url = $null
    for ($i = 0; $i -lt 80; $i++) {
        Start-Sleep -Milliseconds 500
        if ($tunnel.HasExited) { throw "Tunnel exited. Check $tunnelErr" }
        $log = if (Test-Path -LiteralPath $tunnelErr) { Get-Content -LiteralPath $tunnelErr -Raw } else { '' }
        if ($log -match 'https://[a-z0-9-]+\.trycloudflare\.com') { $url = $Matches[0]; break }
    }
    if (-not $url) { throw "Tunnel did not provide an address. Check $tunnelErr" }
    Write-Output "Trial URL: $url"
    Write-Output "Backend PID: $($backend.Id); tunnel PID: $($tunnel.Id)"
    Write-Output "Logs: $runtime"
} catch {
    if ($tunnel -and -not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id }
    if ($backend -and -not $backend.HasExited) { Stop-Process -Id $backend.Id }
    throw
} finally {
    $env:QUANT_TRIAL_MODE = $oldMode
    $env:OMP_NUM_THREADS = $oldOmp
    $env:OPENBLAS_NUM_THREADS = $oldBlas
    $env:MKL_NUM_THREADS = $oldMkl
}
