# Единая точка входа: воркер + localtunnel/Vercel watcher (ноутбук + бот на Vercel).
# Запуск из корня репо:
#   powershell -ExecutionPolicy Bypass -File scripts\start_laptop.ps1
#
# Откроется второе окно с воркером (если ещё не запущен). Это окно — туннель; не закрывайте.

param(
    [switch]$RestartWorker,
    [switch]$RestartWatcher,
    [ValidateSet("localtunnel", "cloudflared")]
    [string]$Tunnel = "localtunnel"
)

$ErrorActionPreference = "Stop"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $Root

$py = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) {
    Write-Error "Нет .venv. Создайте: python -m venv .venv && .\.venv\Scripts\pip install -r requirements.txt"
}

if (-not (Test-Path (Join-Path $Root ".env"))) {
    Write-Error "Нет файла .env — скопируйте из .env.example и заполните."
}

function Test-WorkerUp {
    return [bool](Get-NetTCPConnection -LocalPort 8080 -State Listen -ErrorAction SilentlyContinue)
}

if ($RestartWorker -and (Test-WorkerUp)) {
    Write-Host "Перезапуск воркера на :8080…" -ForegroundColor Yellow
    $workerPid = (Get-NetTCPConnection -LocalPort 8080 -State Listen).OwningProcess | Select-Object -First 1
    Stop-Process -Id $workerPid -Force -ErrorAction SilentlyContinue
    Start-Sleep -Seconds 2
}

if (-not (Test-WorkerUp)) {
    Write-Host "Запуск воркера в отдельном окне (python -m streamer.worker)…" -ForegroundColor Cyan
    Start-Process -FilePath $py -ArgumentList "-m", "streamer.worker" -WorkingDirectory $Root
    $deadline = (Get-Date).AddSeconds(30)
    while ((Get-Date) -lt $deadline) {
        if (Test-WorkerUp) { break }
        Start-Sleep -Seconds 1
    }
    if (-not (Test-WorkerUp)) {
        Write-Error "Воркер не поднялся за 30 с. Проверьте окно воркера и .env"
    }
} else {
    Write-Host "Воркер уже слушает :8080" -ForegroundColor Green
}

function Get-WatcherKind([string]$CommandLine) {
    if ($CommandLine -like "*cloudflared_vercel_watch*") { return "cloudflared" }
    if ($CommandLine -like "*localtunnel_vercel_watch*") { return "localtunnel" }
    return "unknown"
}

$watchers = @(Get-CimInstance Win32_Process -Filter "Name='python.exe'" -ErrorAction SilentlyContinue |
    Where-Object {
        $cmd = $_.CommandLine
        $cmd -like "*localtunnel_vercel_watch*" -or $cmd -like "*cloudflared_vercel_watch*"
    })
if ($watchers.Count -gt 0) {
    $runningKind = Get-WatcherKind $watchers[0].CommandLine
    $runningPid = $watchers[0].ProcessId
    if ($RestartWatcher) {
        Write-Host "Перезапуск watcher ($runningKind, PID $runningPid)…" -ForegroundColor Yellow
        foreach ($w in $watchers) {
            Stop-Process -Id $w.ProcessId -Force -ErrorAction SilentlyContinue
        }
        Start-Sleep -Seconds 2
    } elseif ($runningKind -eq $Tunnel) {
        Write-Host "Watcher ($Tunnel) уже работает (PID $runningPid). Окно с туннелем не закрывайте." -ForegroundColor Green
        Write-Host "Перезапуск: добавьте -RestartWatcher" -ForegroundColor DarkGray
        exit 0
    } else {
        Write-Error @"
Watcher уже запущен ($runningKind, PID $runningPid), а вы просите -Tunnel $Tunnel.
Остановите Ctrl+C в том окне или перезапустите:
  powershell -ExecutionPolicy Bypass -File scripts\start_laptop.ps1 -Tunnel $Tunnel -RestartWatcher
"@
    }
}

if ($Tunnel -eq "cloudflared") {
    $watchPath = Join-Path $Root "scripts\cloudflared_vercel_watch.py"
    $tunnelLabel = "cloudflared (рекомендуется)"
} else {
    $watchPath = Join-Path $Root "scripts\localtunnel_vercel_watch.py"
    $tunnelLabel = "localtunnel"
}

Write-Host @"

=== Туннель ($tunnelLabel) + Vercel (держите ЭТО окно открытым) ===
Проверка: https://tg-radio-streamer.vercel.app/health  -> worker.ok: true
Telegram: /status
Автозапуск при входе (без админа): deploy\windows\install_local_supervisor.ps1
Автозапуск (админ, задачи планировщика): deploy\windows\install_autostart.ps1 -Tunnel $Tunnel

"@ -ForegroundColor Cyan

& $py $watchPath @args