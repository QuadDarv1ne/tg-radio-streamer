<#
  Простой watchdog для стрима радио в ОДИН эфир без бота (Windows).
  Установка ffmpeg:  winget install Gyan.FFmpeg
  Запуск:
    powershell -ExecutionPolicy Bypass -File radio.ps1 -RtmpUrl "rtmps://dc4-1.rtmp.t.me/s/CHAT:KEY"
    (или задайте переменную окружения RTMP_URL и запускайте без параметров)

  Отличия от наивного варианта:
    - https вместо http (не ловим ошибку -138 на порту 80);
    - чёрная видеодорожка 640x360@10fps — Telegram стабильнее держит соединение;
    - автопереподключение к радио; перезапуск ffmpeg с паузой при сбоях.
#>
param(
    [string]$RtmpUrl = $env:RTMP_URL,
    [string]$RadioUrl = "https://stream.radioparadise.com/aac-320",
    [int]$RestartDelaySec = 5
)

if (-not $RtmpUrl) {
    Write-Error "Не задан RTMP-ключ. Запустите: .\radio.ps1 -RtmpUrl `"rtmps://...`""
    exit 1
}

if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) {
    Write-Error "ffmpeg не найден. Установите: winget install Gyan.FFmpeg"
    exit 1
}

Write-Host "Стримим $RadioUrl -> RTMP (Ctrl+C для остановки)" -ForegroundColor Cyan
$restarts = 0

while ($true) {
    $restarts++
    $ts = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
    Write-Host "[$ts] запуск ffmpeg (попытка $restarts)"

    ffmpeg -re `
        -reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5 `
        -i $RadioUrl `
        -f lavfi -i "color=c=black:s=640x360:r=10" `
        -map 1:v -map 0:a `
        -c:v libx264 -preset ultrafast -tune stillimage -pix_fmt yuv420p -color_range tv -b:v 80k `
        -af aresample=async=1:first_pts=0 -c:a aac -b:a 160k -ac 2 -ar 44100 `
        -f flv $RtmpUrl

    $ts = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
    Write-Warning "[$ts] ffmpeg завершился с кодом $LASTEXITCODE — перезапуск через $RestartDelaySec с."
    Start-Sleep -Seconds $RestartDelaySec
}
