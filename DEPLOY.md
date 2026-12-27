# Справочник: деплой tg-radio-streamer в облако

Пошаговый справочник по запуску стримера-воркера в облаке: российские VPS
(Timeweb Cloud, Beget), Yandex Cloud, VK Cloud, Docker на любом VPS, а также
Fly.io / Railway. Бот уже может жить на Vercel (полный, aiogram) или Netlify
(упрощённый, Python 3.8) — здесь настраивается только воркер.

---

## 1. Архитектура: кто где живёт

```
 Telegram ──webhook──► Vercel (api/index.py, бот aiogram)  ──HTTP──►  воркер (FFmpeg)
                              │                                        control API :8080
                              │                                              │
                              └── Netlify (резерв, stdlib-бот)        ffmpeg ─┴─► rtmps://dc4-1.rtmp.t.me
                                                                              (эфиры Telegram)
```

- **Бот** — serverless-функция (Vercel/Netlify). Принимает вебхук Telegram,
  управляет воркером по HTTP (`CONTROL_URL` + `CONTROL_TOKEN`).
- **Воркер** — долгоживущий процесс (`python -m streamer.worker`): держит
  ffmpeg-процессы, автоперезапускает упавшие (watchdog), отвечает на control API
  на порту 8080. Serverless для него непригоден — процесс должен жить 24/7.
- **Один источник на один ключ**: на каждую цель запускается свой ffmpeg.

Ключевое правило: у Vercel/Netlify нет фиксированных исходящих IP, поэтому порт
8080 воркера открыт всему интернету и **защищён токеном CONTROL_TOKEN** — без
заголовка `X-Control-Token` все запросы (кроме `/`, `/health`, `/metrics`) получают 401.

## 2. Переменные окружения воркера

Воркеру нужен `.env` со следующими переменными (пример — `.env.example`):

| Переменная | Обязательна | Что задаёт |
|---|---|---|
| `TELEGRAM_BOT_TOKEN` | да | Токен бота — воркер шлёт уведомления о падениях стрима админам |
| `ADMIN_IDS` | да | id админов через запятую (кому уведомления) |
| `CONTROL_TOKEN` | **да, обязательно** | Токен защиты control API (совпадает с тем же на Vercel) |
| `SEED_TARGETS` | да | Цели: `имя1=rtmps://...;имя2=rtmps://...` |
| `AUTO_START` | нет (=1) | `1` — включённые цели стартуют с воркером |
| `RADIO_URL` | нет | Источник звука (по умолчанию Radio Paradise AAC-320) |
| `VIDEO_MODE` | нет (=black) | `black` — чёрный кадр (стабильнее всего), `image`, `none` |
| `VIDEO_IMAGE` / `VIDEO_SIZE` / `VIDEO_FPS` / `VIDEO_BITRATE` | нет | Картинка/разрешение/FPS/битрейт видеодорожки |
| `VIDEO_ENCODER` | нет (=libx264) | Энкодер видео: `libx264` (CPU) или `auto` — автоопределение GPU (`h264_nvenc`/`h264_qsv`/`h264_amf`), иначе CPU |
| `FFMPEG_BIN` | нет (=ffmpeg) | Путь к ffmpeg |
| `DATA_DIR` | нет (=data) | Каталог `targets.json` и логов ffmpeg |
| `CONTROL_HOST` / `CONTROL_PORT` | нет (=0.0.0.0:8080) | Адрес control API |

**НЕ нужны воркеру** (это переменные бота): `CONTROL_URL`, `WEBHOOK_SECRET`.

---

## 3. Timeweb Cloud (рекомендуется)

Дешевле всех подходит: минимальной машины хватает, оплата российскими картами.

1. [Регистрация в Timeweb Cloud](https://timeweb.cloud/), пополнение баланса
   (минимальная VPS — порядка 200–350 ₽/мес).
2. Панель → **Облако → Серверы → Создать сервер**:
   - ОС: **Ubuntu 24.04**;
   - конфигурация: **1 vCPU / 1 ГБ RAM / 15 ГБ NVMe** — этого достаточно
     (x264 ultrafast 640x360@10fps — лёгкая нагрузка, CPU ~5–10%);
   - локация: Санкт-Петербург или Москва;
   - доступ: SSH-ключ (рекомендуется) или пароль root.
3. Дождитесь статуса «Активен» и скопируйте публичный IP.
4. Подключитесь: `ssh root@IP_СЕРВЕРА`.

### Установка (все шаги на сервере под root)

```bash
apt update && apt upgrade -y
apt install -y ffmpeg python3-venv git ufw

useradd -m -s /bin/bash radio
git clone https://github.com/QuadDarv1ne/tg-radio-streamer /opt/tg-radio-streamer
cd /opt/tg-radio-streamer
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
chown -R radio:radio /opt/tg-radio-streamer
```

Создайте `.env` (например, `nano /opt/tg-radio-streamer/.env`):

```ini
TELEGRAM_BOT_TOKEN=токен_бота
ADMIN_IDS=7300693178,7261037954
CONTROL_TOKEN=длинная_случайная_строка
SEED_TARGETS=hizhina=rtmps://...новый_ключ...;zametki=rtmps://...новый_ключ...
AUTO_START=1
FFMPEG_BIN=ffmpeg
```

> `CONTROL_TOKEN` сгенерируйте на сервере: `openssl rand -hex 32`

Фаервол и сервис:

```bash
ufw allow 22 && ufw allow 8080 && ufw enable
cp deploy/systemd/tg-radio-streamer.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now tg-radio-streamer
systemctl status tg-radio-streamer --no-pager
```

Проверка на сервере:

```bash
curl -s http://127.0.0.1:8080/health        # {"ok":true,...} + ресурсы (CPU/RAM/диск/GPU)
curl -s http://127.0.0.1:8080/metrics     # Prometheus text (без токена)
curl -s -H "X-Control-Token: ТОКЕН" http://127.0.0.1:8080/status
```

Мониторинг ресурсов: `/status` и `/health` показывают загрузку CPU, объём/заполненность
диска (SSD), память и GPU (если есть `nvidia-smi`). Те же значения отдаются в Prometheus
(`tg_radio_cpu_percent`, `tg_radio_memory_percent`, `tg_radio_disk_percent`,
`tg_radio_disk_free_bytes`, `tg_radio_gpu_util_percent`, `tg_radio_gpu_memory_*`) — отдельной
настройки не требуется. Бот показывает ресурсы в `/status` и сводке метрик.

---

## 4. Beget VPS

Аналогично Timeweb, отличия только в панели:

1. [beget.com](https://beget.com/) → раздел **VPS** → заказать сервер
   (Ubuntu 24.04, 1 vCPU / 1 ГБ — тариф начальный, оплата российской картой).
2. Root-пароль и IP придут в письмо/панель; `ssh root@IP`.
3. Дальше **всё то же самое**, что в разделе Timeweb (шаг «Установка»).

---

## 5. Yandex Cloud

Дороже (минимальная полезная ВМ ~700–1000 ₽/мес), зато новым пользователям
даётся грант 3000 ₽. Виртуальные машины — в сервисе Compute Cloud.

1. [console.yandex.cloud](https://console.yandex.cloud/) → создать **платёжный
   аккаунт** (карта для активации, списаний при гранте нет) и **каталог**.
2. **Compute Cloud → Виртуальные машины → Создать ВМ**:
   - образ: **Ubuntu 24.04 LTS**;
   - vCPU: 2 (или 1 с гарантированной долей 100%: вариант «burstable» 5%/20%
     для стрима не берём — x264 требует реального CPU);
   - RAM: 2 ГБ;
   - доступ: SSH-ключ (логин `radio` или `yc-user`).
3. **Важно — группы безопасности**: по умолчанию закрыто всё. В настройках ВМ
   (или в VPC → Группы безопасности → default → правила) добавьте входящие:
   - TCP 22 (SSH) — от 0.0.0.0/0;
   - TCP 8080 (control API) — от 0.0.0.0/0.
4. Публичный IP: «Случайный» (он изменится при удалении ВМ — для фиксированного
   нужен зарезервированный адрес).
5. Подключиться: `ssh yc-user@IP`, далее **всё то же самое**, что в разделе
   Timeweb (шаг «Установка»).

---

## 6. VK Cloud

Грант новым проектам, инфраструктура похожа на Yandex Cloud.

1. [mcs.mail.ru](https://mcs.mail.ru/) → регистрация по VK ID → создать
   **проект** (грант активируется автоматически).
2. **Облачные вычисления → Виртуальные машины → Создать**:
   - ОС: Ubuntu 24.04;
   - конфигурация: 1 vCPU / 1 ГБ (или 2/2);
   - ключ SSH: создать/загрузить.
3. **Сеть**: после создания ВМ назначьте ей плавающий IP (Floating IP) и
   настройте **группу безопасности**: входящие TCP 22 и TCP 8080 от 0.0.0.0/0.
4. `ssh ubuntu@FLOATING_IP`, далее **всё то же самое**, что в разделе Timeweb.

---

## 7. Docker на любом VPS (универсальный вариант)

Если удобнее Docker — на любой машине с Docker 24+ вместо systemd:

```bash
git clone https://github.com/QuadDarv1ne/tg-radio-streamer
cd tg-radio-streamer
nano .env          # переменные из раздела 2 (env_file уже прописан в compose)
docker compose up -d --build
docker compose logs -f          # смотреть запуск
```

`docker-compose.yml` уже открывает 8080 и монтирует `./data` (targets.json
переживает пересоздание контейнера). Обновление: `git pull && docker compose up -d --build`.

---

## 8. Fly.io и Railway (готовые, но нужна карта)

Всё уже подготовлено, блокирует только оплата (российские карты не принимаются):

- **Fly.io**: `bash deploy/fly_deploy.sh` — идемпотентный скрипт (приложение +
  том `radio_data` + секреты + деплой + проверка health). `deploy/fly.toml`
  монтирует том в `/app/data`. Требует привязанную карту (trial ended).
- **Railway**: `deploy/railway.toml` + Dockerfile — деплой сервиса из GitHub,
  переменные задаются в панели, прилинковать том к `/app/data`.

---

## 9. Финал (одинаковый для всех вариантов)

### 9.1 Подключить бота к воркеру

На **Vercel** (панель проекта → Settings → Environment Variables) добавьте:

| Переменная | Значение |
|---|---|
| `CONTROL_URL` | `http://IP_СЕРВЕРА:8080` |
| `CONTROL_TOKEN` | тот же токен, что в `.env` воркера |

Затем **Redeploy** (Deployments → Redeploy из последнего деплоя) — переменные
подхватываются только новым деплоем.

### 9.2 Проверка

1. На сервере: `curl -s http://127.0.0.1:8080/health` → JSON с `"ok":true` и
   счётчиками `running_streams` / `targets_total`. С локальной машины то же самое:
   `python scripts/check_worker.py http://IP:8080 --token "$CONTROL_TOKEN"`.
2. В Telegram (у бота @RadioPilotBot): `/status` — бот показывает цели,
   uptime, рестарты; `/play` — запускает эфиры; `/source <url>` — меняет радио.
3. В эфире Telegram должно появиться изображение и звук. Если картинка чёрная —
   так и задумано (`VIDEO_MODE=black`); можно `/source` другую радиостанцию.

### 9.3 Webhook

Webhook уже установлен на Vercel (`https://tg-radio-streamer.vercel.app/webhook`
с секретом) и **менять его не нужно** — воркер подключается к боту, а не наоборот.

### 9.4 Обновить RTMP-ключи эфиров

Старые ключи были скомпрометированы (показаны в чате). Создайте новые эфиры в
Telegram (через BotFather-подключённые каналы / «Эфиры») и обновите их ботом:

```
/add hizhina rtmps://dc4-1.rtmp.t.me/s/НОВЫЙ_КАНАЛ:НОВЫЙ_КЛЮЧ
/add zametki rtmps://dc4-1.rtmp.t.me/s/ДРУГОЙ_КАНАЛ:НОВЫЙ_КЛЮЧ
```

Живые стримы при обновлении ключа перезапускаются автоматически. Ключи также
можно поправить прямо в `data/targets.json` на сервере и перезапустить сервис.

---

## 10. Безопасность

- **CONTROL_TOKEN обязателен**: порт 8080 открыт всему интернету (у Vercel нет
  фиксированных исходящих IP). Без токена любой желающий сможет /start /stop
  ваши эфиры. Токен проверяется middleware, /health доступен без токена.
- SSH — только по ключу: в `/etc/ssh/sshd_config` установите
  `PasswordAuthentication no` и `systemctl restart ssh`.
- Уведомления: воркер шлёт админам (`ADMIN_IDS`) сообщения о падении/восстановлении
  стрима напрямую через Bot API — с сервера в облаке Telegram доступен без блокировок.
- Альтернатива открытому порту: облачный туннель (cloudflared / Tailscale Funnel)
  с политиками доступа — но это отдельная настройка; для личного бота токен
  считается достаточным.

## 10.1 Домашний ПК + Vercel: localtunnel без ручного CONTROL_URL

Если воркер на **ноутбуке**, а бот на **Vercel**, порт 8080 снаружи не открывают — нужны
**localtunnel** и два долгоживущих процесса на ПК. Бот в Telegram при этом работает через
webhook на Vercel; **`run_local.py` не запускайте** — иначе два бота будут бороться за апдейты.

### Один раз (настройка)

```bash
npm i -g vercel
vercel login
vercel link          # в корне репозитория: tg-radio-streamer
python scripts/set_webhook.py https://tg-radio-streamer.vercel.app
```

В `.env` на ноутбуке: `CONTROL_TOKEN`, `TELEGRAM_BOT_TOKEN`, `ADMIN_IDS`, цели в `data/targets.json`
или `SEED_TARGETS`. На Windows для стабильного FFmpeg без дублей процессов задайте прямой путь:
`FFMPEG_BIN=C:\Users\…\scoop\apps\ffmpeg\current\bin\ffmpeg.exe` (не scoop-shim).

### Каждый день и после перезагрузки ноутбука

**Рекомендуется (Windows)** — одна команда; воркер откроется во втором окне, туннель остаётся в текущем:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\start_laptop.ps1
```

После обновления кода воркера (FFmpeg и т.п.): `scripts\start_laptop.ps1 -RestartWorker`.

Альтернатива — **два терминала** в каталоге репозитория (`.venv`):

| Окно | Команда | Зачем |
|------|---------|--------|
| **1** | `python -m streamer.worker` | FFmpeg, control API `:8080`, watchdog, логи в `data/logs/` |
| **2** | `python scripts/localtunnel_vercel_watch.py` | HTTPS-туннель → Vercel; health-check; автоперезапуск |

Окно с `localtunnel_vercel_watch.py` **не закрывайте** — иначе через несколько минут Vercel снова увидит 502.
Остановка: `Ctrl+C` в обоих, сначала туннель, потом воркер.

**Ленивый вариант — супервайзер** (`scripts/local_supervisor.py`): сам поднимает воркер и
туннель-вотчер, перезапускает упавших с экспоненциальным backoff, шлёт алерты в Telegram
(cooldown 15 мин). Запуск: `.venv\Scripts\python.exe scripts\local_supervisor.py`.
Автозапуск при входе в Windows без прав админа:
`powershell -ExecutionPolicy Bypass -File deploy\windows\install_local_supervisor.ps1`
(ярлык в Startup + задача Kick каждые 5 мин + ежедневный бэкап `data/` в 09:00;
удаление — тот же скрипт с `-Remove`).

После старта проверьте в Telegram: `/status` (▶️ цели) и при необходимости `/play`.
Проверка с ПК: `https://tg-radio-streamer.vercel.app/health` → `worker.ok: true`.

### Что делает `localtunnel_vercel_watch.py`

1. Запускает `npx localtunnel@2.0.2 --port 8080`, ждёт строку `your url is: https://….loca.lt`.
2. Проверяет `GET /health` через туннель (заголовок `Bypass-Tunnel-Reminder`).
3. Пишет URL в **`.env`** (`CONTROL_URL`).
4. Через CLI обновляет **CONTROL_URL** на Vercel и при **смене URL** делает **`vercel --prod`**.
5. Держит чтение stdout localtunnel (иначе процесс падает через ~5–10 мин).
6. Каждые ~45 с повторяет health-check; при 502/обрыве — новый туннель и синхронизация.

Флаги:

- `--no-vercel` — только `.env`, без Vercel CLI.
- `--no-deploy` — обновить env на Vercel без redeploy.
- `python scripts/push_vercel_env.py --url-only` — разовая синхронизация URL из `.env`.

Для CI без браузера: **`VERCEL_TOKEN`** в окружении (Vercel → Account → Tokens).

Стабильный URL без смены поддомена: **Cloudflare Tunnel** / VPS — см. §10 и таблицу ниже.

## 11. Диагностика

| Симптом | Причина / решение |
|---|---|
| `systemctl status` зелёный, но в `/status` цели не running | Смотрите `journalctl -u tg-radio-streamer -f` и `data/logs/<имя>.log` (stderr ffmpeg) |
| `Error number -138` в логе цели | RTMP-конечная точка недоступна: неверный ключ эфира, эфир закрыт, или исходящий RTMPS заблокирован (в РФ с домашнего ПК — провайдером; с VPS — нет) |
| `ffmpeg не найден` | `apt install ffmpeg` или задать `FFMPEG_BIN` |
| Бот отвечает «Воркер-стример не подключён» / HTTP 502 | Туннель localtunnel упал или зомби: запустите `scripts\start_laptop.ps1` и держите окно watcher открытым; проверьте `https://tg-radio-streamer.vercel.app/health` |
| Бот отвечает «Воркер-стример не подключён» | На Vercel не задан `CONTROL_URL`/`CONTROL_TOKEN` или нет Redeploy; проверьте также, что `ufw`/группа безопасности пропускает 8080 |
| `curl: (7) connection refused` с Vercel, а локально health OK | Порт 8080 закрыт фаерволом облака (Yandex/VK: группы безопасности) |
| Уведомления не приходят | У воркера неверный `TELEGRAM_BOT_TOKEN`/`ADMIN_IDS`, или исходящие к api.telegram.org закрыты |

## 12. Сводная таблица

| Провайдер | Цена | Оплата РФ-картой | Готовые материалы в репо |
|---|---|---|---|
| Timeweb Cloud | ~200–350 ₽/мес | да | systemd-юнит, Dockerfile |
| Beget VPS | ~300–400 ₽/мес | да | systemd-юнит, Dockerfile |
| Yandex Cloud | ~700–1000 ₽/мес (грант 3000 ₽) | да | systemd-юнит, Dockerfile |
| VK Cloud | грант, далее платно | да | systemd-юнит, Dockerfile |
| Любой VPS + Docker | от $4 | зависит | docker-compose.yml |
| Fly.io | ~$2–3/мес | нет | fly_deploy.sh, fly.toml |
| Railway | ~$5+/мес | нет | railway.toml, Dockerfile |

---

*Автор: Дуплей Максим Игоревич - Dupley Maxim Igorevich (maestro7it, quadd4rv1n7)*
