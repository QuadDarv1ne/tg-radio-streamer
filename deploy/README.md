# Деплой и сопровождение

| Каталог | Содержимое |
|---------|------------|
| [systemd/](systemd/) | Юниты воркера и `watch_worker` timer |
| [prometheus/](prometheus/) | Scrape-конфиг и примеры алертов |
| [fly.toml](fly.toml), [railway.toml](railway.toml) | Облачные платформы |
| [windows/radio.ps1](windows/radio.ps1) | Один эфир без бота (PowerShell) |

Перед первым запуском на машине с `.env`:

```bash
python scripts/doctor.py
```

Подробные сценарии — [DEPLOY.md](../DEPLOY.md) и [README.md](../README.md).