#!/usr/bin/env bash
# Разовый деплой воркера на Fly.io.
#
# Требования:
#   - flyctl залогинен (fly auth whoami)
#   - на аккаунте привязана карта (fly.io/trial) — без неё не создаются
#     ни приложение, ни том
#
# Запуск из корня репозитория:
#   bash deploy/fly_deploy.sh
#
# Переменные берутся из .env (TELEGRAM_BOT_TOKEN, ADMIN_IDS, CONTROL_TOKEN,
# SEED_TARGETS, AUTO_START); APP_NAME и REGION можно переопределить окружением.
set -euo pipefail

APP_NAME="${APP_NAME:-tg-radio-streamer}"
REGION="${REGION:-ams}"

# .env читаем через python-dotenv, а не source: в SEED_TARGETS есть «;»,
# и bash разбил бы строку на команды. Значения печатаются shell-quoted.
if [ -f .env ]; then
  PY=".venv/Scripts/python.exe"
  [ -x "$PY" ] || PY="python3"
  eval "$("$PY" - <<'PY'
import shlex
from dotenv import dotenv_values

for key in ("TELEGRAM_BOT_TOKEN", "ADMIN_IDS", "CONTROL_TOKEN", "SEED_TARGETS", "AUTO_START"):
    value = (dotenv_values(".env").get(key) or "").strip()
    if value:
        print(f"export {key}={shlex.quote(value)}")
PY
)"
fi

: "${TELEGRAM_BOT_TOKEN:?TELEGRAM_BOT_TOKEN не задан (.env или переменная окружения)}"
: "${ADMIN_IDS:?ADMIN_IDS не задан (.env или переменная окружения)}"
: "${CONTROL_TOKEN:?CONTROL_TOKEN не задан: control API открыт через force_https, без токена стрим перехватят}"
: "${SEED_TARGETS:?SEED_TARGETS не задан}"

echo "==> Приложение: $APP_NAME (регион $REGION)"

if ! fly apps list 2>/dev/null | grep -q "^$APP_NAME"; then
  echo "==> Создаю приложение"
  fly apps create "$APP_NAME"
else
  echo "==> Приложение уже существует"
fi

# том создаётся один раз: повторный вызов падает с "already exists" — это нормально
if ! fly volumes list --app "$APP_NAME" 2>/dev/null | grep -q "radio_data"; then
  echo "==> Создаю том radio_data"
  fly volumes create radio_data --app "$APP_NAME" --size 1 --region "$REGION" --yes
else
  echo "==> Том radio_data уже есть"
fi

echo "==> Записываю секреты"
fly secrets set \
  TELEGRAM_BOT_TOKEN="$TELEGRAM_BOT_TOKEN" \
  ADMIN_IDS="$ADMIN_IDS" \
  CONTROL_TOKEN="$CONTROL_TOKEN" \
  SEED_TARGETS="$SEED_TARGETS" \
  AUTO_START="${AUTO_START:-1}" \
  DATA_DIR=/app/data \
  --app "$APP_NAME"

echo "==> Собираю и деплою"
fly deploy --config deploy/fly.toml --app "$APP_NAME"

echo "==> Проверяю"
sleep 10
fly status --app "$APP_NAME" || true
curl -fsS "https://$APP_NAME.fly.dev/health" && echo " <- health OK"

cat <<EOF

Готово. CONTROL_URL для бота на Vercel/Netlify:
  https://$APP_NAME.fly.dev

Не забудьте:
  - установить вебхук:  python scripts/set_webhook.py https://<ваш-проект>.vercel.app --secret <WEBHOOK_SECRET>
  - обновить RTMP-ключи целей (они были показаны в чате):  /add <имя> <новый ключ>
EOF