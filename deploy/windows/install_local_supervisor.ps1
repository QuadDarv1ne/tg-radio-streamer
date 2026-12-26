<#
  Автозапуск супервайзера tg-radio-streamer (облачный режим: бот на Vercel,
  воркер + туннель локально под надзором).

  Установка (от имени пользователя, без админа):
    powershell -ExecutionPolicy Bypass -File deploy\windows\install_local_supervisor.ps1
  Удаление:
    powershell -ExecutionPolicy Bypass -File deploy\windows\install_local_supervisor.ps1 -Remove

  Способы автозапуска (проверены на машине без прав админа):
    • Логон: ярлык в Startup (pythonw scripts\local_supervisor.py, без окна) —
      Register-ScheduledTask с AtLogOn без админа даёт «Отказано в доступе».
    • Kick каждые 5 мин: задача планировщика TgRadio-Supervisor-Kick
      (schtasks /SC MINUTE) — lock супервайзера не даёт задвоить процесс.
    • Ежедневный бэкап data/: задача TgRadio-Backup-Daily в 09:00.
#>
param([switch]$Remove)

$ErrorActionPreference = "Stop"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$py = Join-Path $Root ".venv\Scripts\python.exe"
$pyw = Join-Path $Root ".venv\Scripts\pythonw.exe"
if (-not (Test-Path $py)) {
    Write-Error "Нет .venv в $Root — создайте venv: python -m venv .venv && .\.venv\Scripts\pip install -r requirements.txt"
}
if (-not (Test-Path (Join-Path $Root ".env"))) {
    Write-Error "Нет .env — скопируйте из .env.example и заполните."
}

$taskKick = "TgRadio-Supervisor-Kick"
$taskBackup = "TgRadio-Backup-Daily"

if ($Remove) {
    # ярлык логона
    $startup = [Environment]::GetFolderPath("Startup")
    $lnk = Join-Path $startup "TgRadio Supervisor.lnk"
    if (Test-Path $lnk) { Remove-Item $lnk -Force; Write-Host "Ярлык логона удалён." }
    # задачи
    schtasks /Delete /F /TN $taskKick 2>$null | Out-Null
    schtasks /Delete /F /TN $taskBackup 2>$null | Out-Null
    Write-Host "Задачи $taskKick и $taskBackup удалены." -ForegroundColor Green
    exit 0
}

# 1) Логон: ярлык в Startup (pythonw — без консольного окна)
$startup = [Environment]::GetFolderPath("Startup")
$lnkPath = Join-Path $startup "TgRadio Supervisor.lnk"
$exe = if (Test-Path $pyw) { $pyw } else { $py }
$ws = New-Object -ComObject WScript.Shell
$lnk = $ws.CreateShortcut($lnkPath)
$lnk.TargetPath = $exe
$lnk.Arguments = "scripts\local_supervisor.py"
$lnk.WorkingDirectory = $Root
$lnk.WindowStyle = 7
$lnk.Description = "tg-radio-streamer: супервайзер (воркер + туннель + алерты)"
$lnk.Save()
Write-Host "Логон-ярлык: $lnkPath" -ForegroundColor Green

# 2) Kick каждые 5 минут (schtasks без админа; lock супервайзера против дублей)
$sch = Get-Command schtasks.exe -ErrorAction SilentlyContinue
if ($sch) {
    $kickCmd = "`"$py`" scripts\local_supervisor.py"
    schtasks /Create /F /TN $taskKick /TR $kickCmd /SC MINUTE /MO 5 | Out-Null
    Write-Host "Задача $taskKick создана (каждые 5 мин)." -ForegroundColor Green

    $backupCmd = "`"$py`" scripts\backup_data.py"
    schtasks /Create /F /TN $taskBackup /TR $backupCmd /SC DAILY /ST 09:00 | Out-Null
    Write-Host "Задача $taskBackup создана (ежедневно 09:00)." -ForegroundColor Green
} else {
    Write-Host "schtasks не найден — только логон-ярлык." -ForegroundColor Yellow
}

Write-Host @"

Автозапуск зарегистрирован (облачный режим):
  • логон — ярлык Startup: супервайзер (воркер + туннель + алерты)
  • $taskKick — подъём супервайзера каждые 5 мин
  • $taskBackup — бэкап data/ ежедневно в 09:00

Проверка через минуту:
  http://127.0.0.1:8080/health
  data\logs\tunnel.log — URL туннеля
  бот в Telegram: /status
"@ -ForegroundColor Cyan
