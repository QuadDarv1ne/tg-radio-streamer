#!/bin/bash
# Полная настройка сервера tg-radio-streamer с нуля (Ubuntu 24.04).
# Использование: bash server_setup.sh <IP> [SSH_KEY_PATH]
# Работает и для пересозданной ВМ: идемпотентен, повторный запуск ничего не ломает.
set -euo pipefail

IP="${1:?Usage: server_setup.sh <IP> [ssh_key]}"
KEY="${2:-$HOME/.ssh/id_ed25519}"
SSH="ssh -o StrictHostKeyChecking=accept-new -i $KEY maestro7it@$IP"
REPO="https://github.com/QuadDarv1ne/tg-radio-streamer.git"

echo "=== 1. Проверка сети (Telegram должен быть доступен с сервера) ==="
$SSH 'curl -sS -m 10 -o /dev/null -w "api.telegram.org: %{http_code}\n" https://api.telegram.org/'
$SSH 'timeout 10 bash -c "exec 3<>/dev/tcp/dc4-1.rtmp.t.me/443" && echo "rtmp.t.me:443 OK" || echo "RTMP FAIL!"'

echo "=== 2. Пакеты: ffmpeg, git, venv, ufw, fail2ban, unattended-upgrades ==="
$SSH 'sudo apt-get update -qq && sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq ffmpeg git python3-venv python3-pip ufw fail2ban unattended-upgrades >/dev/null && echo apt OK'

echo "=== 3. Фаервол: только 22 и 8080 ==="
$SSH 'sudo ufw allow 22/tcp >/dev/null; sudo ufw allow 8080/tcp >/dev/null; sudo ufw --force enable >/dev/null; sudo ufw status | grep -c ALLOW'

echo "=== 4. Пользователь radio и каталог /opt/tg-radio-streamer ==="
$SSH 'sudo useradd -m -s /bin/bash radio 2>/dev/null || true; sudo mkdir -p /opt/tg-radio-streamer && sudo chown radio:radio /opt/tg-radio-streamer && echo user+dir OK'

echo "=== 5. Клон репозитория (пропускаем, если уже есть) ==="
$SSH '[ -d /opt/tg-radio-streamer/.git ] && echo "already cloned" || sudo -u radio git clone --depth 1 '"$REPO"' /opt/tg-radio-streamer'

echo "=== 6. venv + зависимости ==="
$SSH 'cd /opt/tg-radio-streamer && [ -d .venv ] || sudo -u radio python3 -m venv .venv; sudo -u radio .venv/bin/pip install -q -r requirements.txt && .venv/bin/python -c "import aiogram, aiohttp" && echo deps OK'

echo "=== 7. Локальный .env на сервер (без VIDEO_ENCODER/FFMPEG_BIN, CONTROL_URL=http://IP:8080) ==="
LOCAL_ENV_SERVER=".tilda_tmp/server_env.txt"
if [ ! -f "$LOCAL_ENV_SERVER" ]; then
  echo "Нет $LOCAL_ENV_SERVER — сначала запусти: python .tilda_tmp/make_server_env.py"
  exit 1
fi
scp -o StrictHostKeyChecking=accept-new -i "$KEY" "$LOCAL_ENV_SERVER" "maestro7it@$IP:/tmp/server_env.txt"
# CR обязателен к срезу: файл готовится на Windows и приходит с CRLF —
# CR в значениях ломает HTTP-заголовки и сверку токена (реальный инцидент 29.12.2026)
$SSH 'sudo sed -i "s/\r$//" /tmp/server_env.txt && sudo install -o radio -g radio -m 600 /tmp/server_env.txt /opt/tg-radio-streamer/.env && rm /tmp/server_env.txt && sudo sed -i "s|^CONTROL_URL=.*|CONTROL_URL=http://'"$IP"':8080|" /opt/tg-radio-streamer/.env && sudo sed -i "s/\r$//" /opt/tg-radio-streamer/.env && echo env OK'

echo "=== 8. Обложки станций (data/art) ==="
$SSH 'cd /opt/tg-radio-streamer && sudo mkdir -p data/art && sudo chown -R radio:radio data && sudo -u radio DATA_DIR=/opt/tg-radio-streamer/data .venv/bin/python scripts/sync_bundled_art.py | tail -1'

echo "=== 9. systemd-сервис ==="
$SSH 'sudo cp /opt/tg-radio-streamer/deploy/systemd/tg-radio-streamer.service /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl enable --now tg-radio-streamer && sleep 8 && systemctl is-active tg-radio-streamer'

echo "=== 10. Бэкапы по cron (ежедневно 04:17 UTC) + лимит journald 100M ==="
$SSH 'CRON_LINE="17 4 * * * /opt/tg-radio-streamer/.venv/bin/python /opt/tg-radio-streamer/scripts/backup_data.py --data-dir /opt/tg-radio-streamer/data --keep 14 >> /var/log/tg-radio-backup.log 2>&1"; ( sudo crontab -l 2>/dev/null | grep -v backup_data.py ; echo "$CRON_LINE" ) | sudo crontab -; sudo mkdir -p /etc/systemd/journald.conf.d; printf "[Journal]\nSystemMaxUse=100M\n" | sudo tee /etc/systemd/journald.conf.d/size.conf >/dev/null; sudo systemctl restart systemd-journald; echo cron+journald OK'

echo "=== 11. Финальная проверка ==="
sleep 5
$SSH 'curl -sS -m 10 http://127.0.0.1:8080/health'
echo
curl -sS -m 15 "http://$IP:8080/health" && echo " <- EXTERNAL OK"

echo ""
echo "=== ГОТОВО. Осталось: обновить CONTROL_URL в Vercel (scripts/push_vercel_env.py --control-url http://$IP:8080 --url-only) и сделать vercel --prod ==="
