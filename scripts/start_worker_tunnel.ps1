# Быстрый HTTPS-туннель к воркеру на :8080 (localtunnel). CONTROL_URL в Vercel → выведенный URL.
# Требуется: Node/npx, запущенный python -m streamer.worker
# Запуск: powershell -File scripts\start_worker_tunnel.ps1

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot\..

if (-not (Get-NetTCPConnection -LocalPort 8080 -State Listen -ErrorAction SilentlyContinue)) {
    Write-Host "Сначала запустите воркер: python -m streamer.worker" -ForegroundColor Yellow
    exit 1
}

Write-Host @"

Туннель localtunnel → http://127.0.0.1:8080
Скопируйте URL в Vercel → CONTROL_URL (Production) → Redeploy.
Для команд бота также задайте CONTROL_TOKEN как в .env.

"@

npx --yes localtunnel@2.0.2 --port 8080