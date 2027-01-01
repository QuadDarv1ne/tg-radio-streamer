# 📻 tg-radio-streamer

Telegram-бот + FFmpeg-стример: гонит интернет-радио (по умолчанию — **Radio Paradise**) в Telegram-эфир, VK и любые RTMP/RTMPS-цели **24/7**, с кнопками управления, уведомлениями о сбоях и сменой ключей на лету.

- **Бот** — aiogram 3: работает на **Vercel** и **Netlify** (webhook) или **локально** (long polling).
- **Стример (воркер)** — FFmpeg под надзором watchdog: **VPS/Docker/systemd**, **домашний ПК**, **Fly.io/Railway**.
- Одновременный стрим в несколько целей: оба ваших Telegram-эфира + VK сразу.
- Автоперезапуск упавших процессов, уведомления админу, ротация RTMP-ключей через бота.

Проверено на Python 3.12 / FFmpeg 7.1 / aiogram 3.34 / FastAPI 0.128: воркер, control API,
watchdog-рестарты, обе serverless-точки и реальная запись потока Radio Paradise (звук
копируется без перекодирования, AAC 320 kbps).

## ⚠️ Сначала о безопасности

RTMP-ключи, которые вы вставляли в переписку, считаются **скомпрометированными** — их видел
любой, у кого есть доступ к чату. Перезапустите эфиры и получите новые ключи, старые строки
нигде в этом проекте не используются. Ключи живут только в `.env` и `data/targets.json`
на машине воркера — оба файла в `.gitignore`, не коммитьте их.

## Архитектура: почему не «всё на Vercel/Netlify»

Vercel и Netlify — serverless-платформы: функция живёт секунды (лимит порядка 10 с на вызов).
FFmpeg-стрим — непрерывный процесс на часы и дни, там ему места нет. Поэтому проект разделён
на две части, которые можно запускать и вместе, и по отдельности:

```
        Telegram (вы)
             │
             ▼
  ┌─────────────────────────┐   HTTP + токен   ┌──────────────────────────────┐
  │ БОТ (aiogram 3)         │ ───────────────▶ │ СТРИМЕР-ВОРКЕР (FFmpeg)      │
  │ • Vercel: api/index.py  │                  │ • python -m streamer.worker  │
  │ • Netlify: netlify/…    │                  │ • control API на :8080       │
  │ • Локально: run_local  │                  │ • watchdog: рестарты 24/7    │
  └─────────────────────────┘                  │ • уведомления админу         │
                                               └──────────────┬───────────────┘
                                                              │ RTMPS / RTMP
                                    ┌─────────────────────────┼──────────────────┐
                                    ▼                         ▼                  ▼
                              Telegram-эфир 1            Telegram-эфир 2     VK / YouTube / …
```

- **Воркер** держит по одному процессу ffmpeg на каждую цель, переживает падения (watchdog
  с экспоненциальной паузой 5→60 с), пишет логи каждой цели в `data/logs/<имя>.log`.
- **Бот** командами и кнопками управляет стримером: локально — прямым вызовом, на
  serverless — через control API воркера (`X-Control-Token`).
- **Локальный режим** (`run_local.py`): бот и стример — один процесс, HTTP не нужен вовсе;
  белый IP не требуется (long polling сам дотягивается до Telegram).

## Быстрый старт: всё локально (5 минут)

Нужны Python 3.10+ и ffmpeg в PATH (`apt install ffmpeg` / `winget install Gyan.FFmpeg`).

```bash
cp .env.example .env        # впишите TELEGRAM_BOT_TOKEN, ADMIN_IDS, SEED_TARGETS
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python run_local.py
```

Бот стартует (long polling), цели из `SEED_TARGETS` автоматически уходят в эфир.
Откройте бота в Telegram: `/status`, `/play`, кнопки под сообщениями. Бота можно добавить
и в группу (дайте ему права администратора) — команды работают там же.

Windows — то же самое: `py -3 -m venv .venv`, `.venv\Scripts\activate`.
Совсем простой вариант без бота — `deploy/windows/radio.ps1`.

## Ноутбук + бот на Vercel (ежедневный режим)

Бот и webhook живут на Vercel; **FFmpeg только на вашем ПК**. После перезагрузки ноутбука
запустите **два процесса** и не закрывайте окна, пока нужен эфир:

```bash
# Один запуск (Windows): воркер в отдельном окне + туннель/Vercel в этом
powershell -ExecutionPolicy Bypass -File scripts\start_laptop.ps1
# Стабильнее localtunnel: -Tunnel cloudflared (нужен cloudflared в PATH)

# Надзор за обоими процессами (backoff-рестарты + алерты в Telegram):
# .venv\Scripts\python.exe scripts\local_supervisor.py

# Автозапуск при входе в Windows (ярлык Startup + задачи планировщика):
# powershell -ExecutionPolicy Bypass -File deploy\windows\install_local_supervisor.ps1
# удалить автозапуск: тот же скрипт с -Remove

# Вручную: терминал 1 — python -m streamer.worker
# терминал 2 — python scripts/localtunnel_vercel_watch.py (vercel login, см. DEPLOY.md §10.1)
```

Второй скрипт поднимает **localtunnel**, обновляет `CONTROL_URL` в `.env` и на Vercel.
**`run_local.py` в этом режиме не используйте** — только воркер + туннель.

Подробная инструкция (Windows, RTMP, диагностика): **[DEPLOY.md](DEPLOY.md)** §10.1.

## Переменные окружения (.env)

| Переменная | Где нужна | По умолчанию | Описание |
|---|---|---|---|
| `TELEGRAM_BOT_TOKEN` | везде | — | токен от @BotFather |
| `ADMIN_IDS` | везде | пусто (открыт всем) | Telegram ID админов через запятую (@userinfobot); сюда же шлются уведомления |
| `WEBHOOK_SECRET` | бот на serverless | — | секрет вебхука, генерирует `scripts/set_webhook.py` |
| `RADIO_URL` | воркер | Radio Paradise AAC 320 | любой http(s) аудиопоток |
| `VIDEO_MODE` | воркер | `black` | `black` / `image` / `none` |
| `VIDEO_SIZE`, `VIDEO_FPS`, `VIDEO_BITRATE` | воркер | `640x360`, `10`, `80k` | параметры чёрной дорожки |
| `VIDEO_ENCODER` | воркер | `libx264` | энкодер видео: `libx264` (CPU) или GPU: `h264_amf` (AMD), `h264_nvenc` (NVIDIA), `h264_qsv` (Intel) — меньше нагрузка на CPU |
| `AUDIO_AAC_BITRATE` | воркер | `128k` | битрейт AAC при перекодировании MP3/FLAC |
| `FFMPEG_THREADS` | воркер | `0` (авто) | лимит потоков на один процесс ffmpeg |
| `FFMPEG_FANOUT` | воркер | `0` | `1` — один ffmpeg на все цели (`tee`); для Telegram RTMP стабильнее `0` |
| `VIDEO_IMAGE` | воркер (для `image`) | — | путь к картинке |
| `SEED_TARGETS` | воркер | пусто | `имя=rtmp-строка;имя2=…` — цели создаются при первом запуске |
| `AUTO_START` | воркер | `1` | стартовать включённые цели при запуске воркера |
| `DATA_DIR` | воркер | `data` | каталог для `targets.json` и логов |
| `FFMPEG_BIN` | воркер | `ffmpeg` | путь к бинарнику |
| `RESTART_BACKOFF_MAX` | воркер | `60` | потолок паузы между автоперезапусками, сек |
| `LOG_MAX_MB` | воркер | `5` | ротация логов ffmpeg: обрезать хвост лога цели перед новым запуском, если он вырос больше лимита (МБ); `0` — не обрезать |
| `LOG_MAX_AGE_DAYS` | воркер | `14` | ротация логов по возрасту: удалять `data/logs/*.log` старше этого числа дней перед новым запуском; `0` — не удалять |
| `FAILOVER_PROBE_INTERVAL` | воркер | `120` | период probe'а радио-источника, сек: если поток умер, воркер сам уходит на живую станцию каталога; `0` — выключено |
| `FAILOVER_PROBE_TIMEOUT` | воркер | `8` | таймаут одного probe'а источника, сек |
| `FAILOVER_RETURN_SUCCESSES` | воркер | `2` | сколько успехов подряд дождаться для возврата на исходный источник |
| `WATCHDOG_INTERVAL` | воркер | `5` | период проверок watchdog (жив ли ffmpeg), сек |
| `BACKUP_ON_TARGET_CHANGE` | воркер | `1` | бэкап `targets.json` в `data/backups/` перед `/add` |
| `BACKUP_KEEP` | воркер | `20` | сколько последних бэкапов хранить |
| `WATCH_DATA_FILES` | воркер | `0` | автоматически применять правки `data/*.json` с диска |
| `WATCH_DATA_INTERVAL` | воркер | `10` | интервал проверки, сек |
| `CONTROL_HOST`, `CONTROL_PORT` | воркер | `0.0.0.0`, `8080` | адрес control API |
| `CONTROL_TOKEN` | обе части | — | секрет API; **обязателен**, если порт открыт наружу |
| `CONTROL_URL` | бот на serverless | — | адрес воркера, например `http://111.22.33.44:8080` |

## Команды бота

| Команда | Что делает |
|---|---|
| `/start`, `/help` | приветствие + главные кнопки |
| `/play` | запустить всё; или одну цель: `/play tg-main`. Уже идущие цели не перезапускаются — эфир не обрывается |
| `/stop` | остановить всё или одну цель |
| `/status` | источник, состояние целей, аптайм, рестарты, последняя ошибка |
| `/targets` | список целей с кнопками ▶️/⏹️ по каждой |
| `/add имя rtmps://…` | добавить цель или **сменить ей ключ** — живой стрим перезапустится |
| `/remove имя` | удалить цель |
| `/radio` | каталог станций с кнопками (или «📻 Радиостанции» на клавиатуре) |
| `/source …` | сменить радио по id (`rp_main`, `evropa_plus`, …), прямой URL или плейлист: `playlist:piano`. Сохраняется в `data/source.txt` |
| `/logs имя [N]` | последние N строк лога ffmpeg цели (по умолчанию 20, максимум 50) — удобно при диагностике RTMP |
| `/summary` | краткая сводка: сколько целей в эфире, сумма рестартов, uptime (Prometheus — `GET /metrics` на воркере) |
| `/events [N]` | журнал событий: падения и восстановления эфиров, ротации ключей, смены станций (до 200 последних) |
| `/reload` | перечитать `data/targets.json` и `data/source.txt` с диска и подогнать ffmpeg (если правили файлы вручную) |

Кнопки: «Запустить всё / Остановить всё / Статус / Цели / Сводка / События / Доступ / С диска / Радиостанции».

**Retune FM ([каталог](https://retunefm.com/radio)):** можно подставить **ссылку на страницу станции**, не только прямой stream — бот и воркер сами достанут URL из страницы (как для Denon/Marantz):

```text
/source https://retunefm.com/radio/dfm-diskach-90-h/
```

Проверка вручную: `python scripts/retunefm_import.py <url> --probe`. Ссылку на весь `/radio` без slug использовать нельзя — нужна конкретная станция.

**Каталог станций:** в боте показываются только проверенные потоки; перед сменой источника URL проверяется на доступность. Раз в сутки можно гонять smoke-test и автоматически скрывать упавшие станции:

```bash
python scripts/probe_stations.py   # или: make probe-stations
# результат → data/station_health.json
```

На Vercel бот читает `station_health` с воркера (`GET /stations/health`). Вручную: `/probe` в Telegram (админы). На воркере по умолчанию автопроверка раз в 24 ч (`STATION_PROBE_INTERVAL_HOURS`).

Windows (Планировщик заданий): дублировать не обязательно, если воркер всегда включён; иначе ежедневно `python scripts/probe_stations.py`.

**Обложки на видео:** `python scripts/fetch_station_art.py` (файлы в `data/art/`, Full HD 1920×1080). Логотип вписывается в кадр без кропа. При смене станции воркер подставляет картинку в эфир. Чтобы обложка ушла в эфир без уменьшения: `VIDEO_SIZE=1920x1080`, `VIDEO_BITRATE=2500k` в `.env`.

**Музыкальные плейлисты 🎵:** свои треки вместо радио — папка `data/playlists/<id>/` (или встроенные в `assets/playlists/`) с mp3 и `playlist.json`:

```json
{"id": "piano", "title": "Фортепиано", "tracks": ["01. Mozart - Turkish March (New Age Piano).mp3", "..."]}
```

- выбор: «🎵 Плейлисты» в меню бота, `/source playlist:piano` или `PUT /source` с `playlist:piano`;
- треки крутятся по кругу (`-stream_loop -1`), сеть не нужна — плейлист не может «отвалиться», failover на радио не срабатывает;
- встроенный плейлист `piano` (4 фортепианных трека) уже в репозитории: `assets/playlists/piano/`;
- обложка плейлиста: положите `cover.jpg` рядом с треками — она показывается в карточках плейлистов на сайте (страница «Станции», под токеном) и отдаётся воркером по `GET /playlists/<id>/cover`;
- источник переживает рестарты воркера (хранится в `data/source.txt`).

## Цели стрима

### Telegram (ваши эфиры)

1. В группе/канале: «Включить видеочат» → «Начать трансляцию» → «Транслировать по RTMP».
2. Telegram выдаст строку вида `rtmps://dc4-1.rtmp.t.me/s/<id_чата>:<ключ>` — это и есть цель.
3. Добавьте её ботом: `/add tg-main rtmps://…`, затем `/play tg-main` — или через
   `SEED_TARGETS` + `AUTO_START=1`, тогда стрим пойдёт сам при старте воркера.

Нюансы (проверены на практике):

- **Один ключ — один источник.** Не запускайте параллельно OBS/FFmpeg/бота на тот же ключ.
- **Новый эфир = новый ключ.** Перезапустили трансляцию — обновите: `/add tg-main <новая строка>`.
- **Только `rtmps://`** — с обычным `rtmp://` Telegram не примет соединение.
- Дайте источнику подключиться, прежде чем анонсировать эфир зрителям.

### VK

VK Видео → «Начать трансляцию»: VK показывает RTMP-адрес и ключ. Чаще всего итоговый URL —
`<адрес>/<ключ>`; точную подсказку VK даёт на странице трансляции. Добавляется так же:
`/add vk-live rtmp://…`. Для VK оставляйте `VIDEO_MODE=black|image` — VK ждёт видеодорожку.

### YouTube, Twitch и любые другие

Любой rtmp(s) URL добавляется как цель. Для платформ, которым нужно видео (YouTube, Twitch),
используйте режим `black`/`image`; режим `none` (только звук) подходит для Telegram.

Качество видеодорожки на слабой ВМ (замеры 2 vCPU, fanout на 3 эфира, x264 superfast):

- `640x360@10` (дефолт) — CPU ~25%;
- `640x360@30` — CPU ~90%: запас мал, следите за watchdog;
- `1280x720@30` — перегруз (CPU 96%, loadavg 5.8 на 2 ядра): не включать;
- `1280x720@15` — стабильно (CPU ~54%, loadavg ~3): компромисс «720p на слабой ВМ».

## Деплой бота (webhook)

### Vercel

```bash
npm i -g vercel
vercel                    # привяжет проект; api/index.py подхватится автоматически
vercel env add TELEGRAM_BOT_TOKEN
vercel env add ADMIN_IDS
vercel env add CONTROL_URL        # например http://111.22.33.44:8080
vercel env add CONTROL_TOKEN      # тот же, что у воркера
vercel env add WEBHOOK_SECRET     # из вывода set_webhook.py
vercel --prod
python scripts/set_webhook.py https://<ваш-проект>.vercel.app
```

`vercel.json` направляет `POST /webhook` в функцию `api/index.py` (FastAPI/ASGI);
`GET /` открывает простую страницу-заглушку из `public/`.

### Netlify

```bash
npm i -g netlify-cli
netlify deploy --prod
# переменные — в панели: Site settings → Environment variables (те же пять, что для Vercel)
python scripts/set_webhook.py https://<ваш-сайт>.netlify.app
```

Функция — `netlify/functions/telegram.py`, `/webhook` проксируется в неё редиректом из
`netlify.toml` (рантайм Python **3.12**, в деплой входят модули `bot/`).

Задайте те же переменные, что для Vercel (`CONTROL_URL`, `CONTROL_TOKEN`, …) — команды
`/play`, `/stop`, `/status`, `/add`, `/remove`, `/source` уходят в control API воркера.
Инлайн-кнопки на Netlify поддерживаются (callback обновляет то же сообщение, без
спама в чате). Меню команд слева: `python scripts/set_webhook.py …` (Vercel/любой
webhook) или автоматически при `/start` на Netlify.

**Prometheus:** воркер отдаёт `GET /metrics` (без токена, как `/health`) — счётчики
`tg_radio_running_streams`, `tg_radio_target_*` по каждой цели, включая
`tg_radio_target_last_spawn_ago_seconds` (сколько секунд назад воркер пытался запустить
цель — по нему удобно алертить «цель включена, но в эфире её нет»). Пример scrape:
[deploy/prometheus/](deploy/prometheus/).

Проверка воркера с мониторинга или вручную:

```bash
python scripts/check_worker.py https://<ваш-воркер> --token "$CONTROL_TOKEN"
python scripts/export_targets.py   # список целей с замаскированными ключами
python scripts/backup_data.py      # бэкап targets.json и source.txt в data/backups/
python scripts/check_worker.py URL --token T --expect-running  # алерт, если эфир не идёт
python scripts/watch_worker.py   # то же + Telegram админам (cron/timer, см. deploy/systemd/)
```

`GET /health` на **Vercel** и **Netlify** возвращает JSON с полем `worker` (быстрая проверка
`CONTROL_URL`). На машине с репозиторием: `make watch` или systemd
[`tg-radio-watch.timer`](deploy/systemd/tg-radio-watch.timer).

Перед сменой ключа через `/add` воркер по умолчанию сам кладёт бэкап в `data/backups/`
(`BACKUP_ON_TARGET_CHANGE=1`). Для Uptime Kuma/cron используйте `--expect-running` или
`--strict-health`.

Локальная разработка: `make test` / `make lint` / `make doctor` (см. [Makefile](Makefile)).

Диагностика перед запуском: `python scripts/doctor.py`. Удалить вебхук для long polling:
`python scripts/set_webhook.py --delete`.

## Деплой воркера (стримера)

> Полный пошаговый справочник по облакам — [DEPLOY.md](DEPLOY.md):
> Timeweb Cloud, Beget, Yandex Cloud, VK Cloud, Docker на любом VPS,
> Fly.io / Railway, переменные окружения, безопасность и диагностика.

### Docker на VPS (рекомендуется)

```bash
# на сервере: git clone …, cd tg-radio-streamer, cp .env.example .env, заполнить
docker compose up -d --build
# опционально Prometheus на :9090:
docker compose -f docker-compose.yml -f docker-compose.monitoring.yml up -d
```

`restart: unless-stopped` + watchdog держат стрим 24/7; `./data` переживает пересоздание
контейнера. Проверка: `curl http://127.0.0.1:8080/status -H "X-Control-Token: <токен>"`.

Не забудьте открыть порт `8080` только так, как вам нужно: если бот на Vercel/Netlify —
порт должен быть виден извне; защитите его `CONTROL_TOKEN`, а лучше — reverse-proxy с HTTPS
(Caddy/Nginx) или Cloudflare Tunnel.

### VPS без Docker (systemd)

```bash
sudo apt update && sudo apt install -y python3-venv ffmpeg
sudo useradd -r -m radio
sudo -u radio git clone <репозиторий> /opt/tg-radio-streamer
cd /opt/tg-radio-streamer && sudo -u radio python3 -m venv .venv
sudo -u radio .venv/bin/pip install -r requirements.txt
sudo -u radio cp .env.example .env   # заполнить
sudo cp deploy/systemd/tg-radio-streamer.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now tg-radio-streamer
journalctl -u tg-radio-streamer -f
```

### Домашний ПК

- **Полный вариант**: `python run_local.py` — бот сам дотягивается до Telegram, белый IP
  не нужен; стрим идёт, пока ПК включён. Хотите автозапуск — оберните в NSSM (Windows) или
  systemd user-юнит (Linux).
- **Без бота, один эфир**: `deploy/windows/radio.ps1` — тот же watchdog, что в вашем
  исправленном PowerShell-скрипте (https + чёрная дорожка + переподключение).

### Fly.io / Railway

Обе платформы умеют наш `Dockerfile`, но **требуют привязанную карту**: у Fly.io
триал заканчивается и без карты `fly apps list` отвечает
«trial has ended, please add a credit card» — деплой до этого не дойдёт.

**Fly.io** (`deploy/fly.toml` уже настроен на 24/7, том и лимиты VM):

```bash
fly auth login
fly volumes create radio_data --size 1 --region ams   # targets.json переживёт перезапуск
fly launch --config deploy/fly.toml --no-deploy       # создаст приложение
fly secrets set TELEGRAM_BOT_TOKEN=… ADMIN_IDS=… CONTROL_TOKEN=… \
  SEED_TARGETS='hizhina=rtmps://…;zametki=rtmps://…' AUTO_START=1
fly deploy
# CONTROL_URL для бота: https://<app>.fly.dev
```

Том обязателен: без него `data/` (цели и выбранный `/source`) стирается при каждом
рестарте машины. `CONTROL_TOKEN` задайте обязательно — control API доступен извне
(`force_https`), без токена любой сможет гонять ваш стрим.

**Railway** (`deploy/railway.toml`): создайте сервис из репозитория — корневой
`Dockerfile` подхватится, конфиг задаёт `restartPolicyType = "ALWAYS"`. Переменные —
в панели (Variables), домен (Settings → Networking) укажите как `CONTROL_URL`.
На Railway файловая система эфемерна: создайте Volume и смонтируйте в `/app/data`,
иначе цели теряются при каждом деплое.

### Совсем без бота (чистый FFmpeg, ваш «вариант 2»)

Если бота не нужно вовсе — воркер справится сам: `SEED_TARGETS` + `AUTO_START=1`
в `.env`, затем `docker compose up -d` (или systemd). Минус — смена ключа требует правки
`.env` и перезапуска, а у бота это одна команда `/add` на лету.

## Уведомления

Если у воркера заданы `TELEGRAM_BOT_TOKEN` + `ADMIN_IDS`, он шлёт администраторам напрямую:

- 🔴 «цель упала (код …), перезапускаю» — при падении процесса;
- 🟢 «поток стабилен после сбоя» — если через 60 с после рестарта всё хорошо;
- 🔁 «ключ цели обновлён, стрим перезапущен» — при ротации через `/add`.

Спам исключён: не чаще одного уведомления на событие за 10 минут.

## Частые вопросы

- **Почему ffmpeg, а не готовый бот-стример?** Вы сами выбрали вариант «свой стример»: он
  не ограничен чужими лимитами, тянет любой RTMP и любой источник, управляется из кода.
- **Звук в Telegram пропадает?** Эфир всегда кодируется в AAC-LC 44.1 kHz (`-c:a aac`):
  `-c:a copy` и full-range JPEG (`yuvj`) в RTMP/FLV часто дают картинку без звука.
  Битрейт задаётся `AUDIO_AAC_BITRATE` (по умолчанию 128k).
- **Зачем чёрная дорожка?** Telegram стабильнее держит соединение, когда в потоке есть
  видео (тот же приём, что в вашем исправленном radio.ps1). Отключается `VIDEO_MODE=none`.
- **Оба эфира одновременно?** Да: на каждую цель — свой процесс ffmpeg и свой ключ.
- **Бот на serverless не отвечает?** Проверьте, что `CONTROL_URL` доступен оттуда, откуда
  работает бот, и что `WEBHOOK_SECRET` совпадает с тем, что выдал `set_webhook.py`.

## Тесты

```bash
pip install -r requirements.txt pytest
pytest -q
```

Тесты не требуют Telegram, ffmpeg и сети: проверяют сборку аргументов FFmpeg,
маскирование RTMP-ключей, хранилище целей (включая очистку .tmp при сбое записи),
логику watchdog (сохранение счётчика рестартов и флага сбоя между перезапусками,
рост паузы при неудачном запуске, поведение `AUTO_START=0`), сохранение выбранного
источника `/source` между перезапусками, отсутствие лишнего перезапуска у `/play`,
экранирование HTML в статусе бота и устойчивость `ADMIN_IDS` к мусору.

## Структура проекта

```
tg-radio-streamer/
├── run_local.py              # локальный режим: бот (polling) + стример в одном процессе
├── api/index.py              # Vercel: тонкая обёртка webhook
├── bot/webhook_app.py        # FastAPI webhook (Vercel)
├── netlify/functions/telegram.py   # Netlify: webhook (Python function)
├── bot/
│   ├── config.py             # переменные окружения бота
│   ├── controller.py         # LocalController / RemoteController (HTTP к воркеру)
│   ├── control_sync.py       # синхронный клиент control API (Netlify)
│   ├── text_commands.py      # текстовые команды для Netlify
│   ├── status_format.py      # HTML-статус для /status
│   └── handlers.py           # команды, кнопки (aiogram)
├── .github/workflows/ci.yml  # pytest на push/PR
├── streamer/
│   ├── config.py             # переменные окружения воркера
│   ├── targets.py            # targets.json (цели, переживает перезапуски)
│   ├── events.py             # журнал событий (data/events.json: падения, ротации, смены)
│   ├── ffmpeg.py             # сборка аргументов ffmpeg
│   ├── playlists.py          # музыкальные плейлисты (playlist:<id>, concat + -stream_loop)
│   ├── notify.py             # уведомления админам через Bot API
│   └── worker.py             # процессы + watchdog + control API (python -m streamer.worker)
├── assets/playlists/piano/   # встроенный плейлист (4 фортепианных трека)
├── tests/                    # тесты (pytest): ffmpeg-аргументы, watchdog, бот
├── scripts/set_webhook.py    # установка вебхука + меню команд
├── scripts/check_worker.py   # health/status воркера (мониторинг)
├── scripts/export_targets.py # цели без секретов в stdout
├── pyproject.toml            # ruff + pytest
├── deploy/
│   ├── systemd/tg-radio-streamer.service
│   ├── windows/radio.ps1     # watchdog без бота (один эфир)
│   └── fly.toml
├── public/index.html         # страница-заглушка
├── Dockerfile, docker-compose.yml, vercel.json, netlify.toml
├── requirements.txt, .env.example, .gitignore, .dockerignore
└── README.md
```
