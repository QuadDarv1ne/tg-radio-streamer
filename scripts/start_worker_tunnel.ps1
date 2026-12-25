# Быстрый HTTPS-туннель к воркеру на :8080 (localtunnel). CONTROL_URL в Vercel → выведенный URL.
# Требуется: Node/npx, запущенный python -m streamer.worker
# Запуск: powershell -File scripts\start_worker_tunnel.ps1

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot\..

if (-not (Get-NetTCPConnection -LocalPort 8080 -State Listen -ErrorAction SilentlyContinue)) {
    Write-Host "Сначала запустите воркер: python -m streamer.worker" -ForegroundColor Yellow
    exit 1
}

$py = Join-Path $PSScriptRoot "..\.venv\Scripts\python.exe"
if (-not (Test-Path $py)) { $py = "python" }

Write-Host @"

Туннель + авто-синхронизация Vercel (нужен vercel login):
  $py scripts\localtunnel_vercel_watch.py

Только туннель и .env, без Vercel:
  $py scripts\localtunnel_vercel_watch.py --no-vercel

"@

& $py (Join-Path $PSScriptRoot "localtunnel_vercel_watch.py") @args