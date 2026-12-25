# Подсказка для Vercel → Settings → Environment Variables (Production).
# Запуск: powershell -File scripts\vercel_prod_env.ps1
# После изменения переменных: Deployments → последний → Redeploy.

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot\..

if (-not (Test-Path .env)) {
    Write-Error "Нет .env — скопируйте из .env.example"
}

Get-Content .env | ForEach-Object {
    if ($_ -match '^\s*([^#=]+)=(.*)$') {
        [System.Environment]::SetEnvironmentVariable($matches[1].Trim(), $matches[2].Trim().Trim('"'), 'Process')
    }
}

try {
    $publicIp = (Invoke-WebRequest -Uri "https://api.ipify.org" -UseBasicParsing -TimeoutSec 8).Content.Trim()
} catch {
    $publicIp = "ВАШ_ПУБЛИЧНЫЙ_IP"
}

$controlUrl = $env:CONTROL_URL
if (-not $controlUrl -or $controlUrl -match '127\.0\.0\.1|localhost') {
    $controlUrl = "http://${publicIp}:8080"
}

Write-Host @"

=== Vercel (tg-radio-streamer) — переменные Production ===

TELEGRAM_BOT_TOKEN     = (как в .env)
ADMIN_IDS              = (как в .env)
CONTROL_TOKEN          = (как в .env)
WEBHOOK_SECRET         = (как в .env — тот же, что в set_webhook.py)
CONTROL_URL            = $controlUrl

Воркер должен слушать 0.0.0.0:8080 и быть доступен с интернета:
  - проброс порта 8080 на роутере на этот ПК, или
  - VPS / Fly.io / туннель (cloudflared), не 127.0.0.1

CLI (после vercel login):
  vercel env add CONTROL_URL production
  vercel --prod

Или: Git push в main → авто-деплой, если проект привязан к GitHub.

"@