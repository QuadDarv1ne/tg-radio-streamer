# Prometheus / Grafana

Воркер отдаёт метрики в формате Prometheus на **`GET /metrics`** (без `X-Control-Token`).

## Быстрый старт

### Docker Compose (рядом с воркером)

```bash
docker compose -f docker-compose.yml -f docker-compose.monitoring.yml up -d
```

Конфиг: [`prometheus-docker.yml`](prometheus-docker.yml) (target `radio:8080`). UI: http://127.0.0.1:9090

### Отдельный Prometheus на хосте

1. На сервере с воркером проверьте:  
   `curl -s http://127.0.0.1:8080/metrics | head`
2. Скопируйте [`prometheus.yml.example`](prometheus.yml.example) и [`alerts.yml.example`](alerts.yml.example)
   (`alerts.yml` рядом с `prometheus.yml`).
3. Укажите в `targets` хост:порт воркера (тот же, что в `CONTROL_URL`, без пути).
4. Перезапустите Prometheus (`/-/reload` или restart).

## Полезные метрики

| Имя | Смысл |
|-----|--------|
| `tg_radio_running_streams` | Сколько ffmpeg сейчас в эфире |
| `tg_radio_targets_enabled` | Целей включено в `targets.json` |
| `tg_radio_target_running{name="..."}` | 1 = цель стримит |
| `tg_radio_target_restarts_total{name="..."}` | Счётчик рестартов watchdog |

## Алерты без Prometheus

На том же VPS можно использовать встроенный скрипт и Telegram:

```bash
# /etc/systemd/system: см. ../systemd/tg-radio-watch.timer
python scripts/watch_worker.py --mode expect-running
```

## Безопасность

`/` `/health` `/metrics` публичны на воркере. Не публикуйте порт 8080 в интернет без необходимости;
лучше scrape из внутренней сети или VPN. Управление (`/start`, `/targets`, …) всегда требует `CONTROL_TOKEN`.