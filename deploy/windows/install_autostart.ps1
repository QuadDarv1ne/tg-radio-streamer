<#
  Регистрация автозапуска воркера и tunnel-watcher при входе в Windows.

  ВНИМАНИЕ: Register-ScheduledTask с триггером AtLogOn требует прав администратора.
  Без админа используйте install_local_supervisor.ps1 — он ставит ярлык в папку
  Startup (работает без админа) и задачи планировщика через schtasks /SC MINUTE.

  Запуск от имени администратора:
    powershell -ExecutionPolicy Bypass -File deploy\windows\install_autostart.ps1
    powershell -ExecutionPolicy Bypass -File deploy\windows\install_autostart.ps1 -Tunnel cloudflared
  Удаление:
    powershell -ExecutionPolicy Bypass -File deploy\windows\install_autostart.ps1 -Remove

param(
    [ValidateSet("localtunnel", "cloudflared")]
    [string]$Tunnel = "localtunnel",
    [switch]$Remove
)
#>

param(
    [ValidateSet("localtunnel", "cloudflared")]
    [string]$Tunnel = "localtunnel",
    [switch]$Remove
)

$ErrorActionPreference = "Stop"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$py = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) {
    Write-Error "Нет .venv в $Root — создайте venv и pip install -r requirements.txt"
}

$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) {
    Write-Warning "Нет прав администратора: Register-ScheduledTask с AtLogOn даст «Отказано в доступе»."
    Write-Warning "Используйте без админа: deploy\windows\install_local_supervisor.ps1 (ярлык Startup + schtasks)."
}

$taskWorker = "TgRadioStreamer-Worker"
$taskTunnel = "TgRadioStreamer-Tunnel"

$actionWorker = New-ScheduledTaskAction -Execute $py -Argument "-m streamer.worker" -WorkingDirectory $Root
$triggerLogon = New-ScheduledTaskTrigger -AtLogOn
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable

if ($Tunnel -eq "cloudflared") {
    $watchScript = Join-Path $Root "scripts\cloudflared_vercel_watch.py"
} else {
    $watchScript = Join-Path $Root "scripts\localtunnel_vercel_watch.py"
}
$actionTunnel = New-ScheduledTaskAction -Execute $py -Argument $watchScript -WorkingDirectory $Root

if ($Remove) {
    Unregister-ScheduledTask -TaskName $taskWorker -Confirm:$false -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $taskTunnel -Confirm:$false -ErrorAction SilentlyContinue
    Write-Host "Задачи $taskWorker и $taskTunnel удалены." -ForegroundColor Green
    exit 0
}

Register-ScheduledTask -TaskName $taskWorker -Action $actionWorker -Trigger $triggerLogon -Settings $settings -Force | Out-Null
Register-ScheduledTask -TaskName $taskTunnel -Action $actionTunnel -Trigger $triggerLogon -Settings $settings -Force | Out-Null

Write-Host @"
Автозапуск зарегистрирован:
  • $taskWorker — python -m streamer.worker
  • $taskTunnel — $Tunnel watcher ($watchScript)

После входа в Windows подождите ~1 мин и проверьте:
  curl http://127.0.0.1:8080/health
  бот: /status

Планировщик заданий → ежедневно probe (опционально):
  $py scripts\probe_stations.py
"@ -ForegroundColor Cyan
