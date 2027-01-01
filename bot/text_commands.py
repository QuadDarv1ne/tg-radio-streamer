"""Разбор текстовых команд бота (синхронно, для Netlify)."""

from __future__ import annotations

import html
import os
from typing import Any

from streamer.version import __version__

from .catalog_health import effective_catalog_stations_from_health, sync_station_health
from .control_sync import ControlSyncError, SyncRemoteController
from .events_format import format_events
from .keyboards import main_keyboard, stations_keyboard, targets_keyboard
from .log_format import format_target_log
from .metrics_format import format_metrics_summary
from .presets import PRESET_SOURCES
from .reply import BotReply
from .station_select import format_set_source_reply, source_url_for_arg, stations_picker_text
from .stations import effective_catalog_stations
from .status_format import format_status
from .validation import check_name, check_rtmp

OFFLINE_MESSAGE = (
    "Воркер-стример не подключён (не задан CONTROL_URL). "
    "Запустите воркер на VPS/ПК и укажите его адрес в переменных Netlify/Vercel."
)

# Ответ кнопки «🔑 Доступ»: как получить токен управления для сайта.
# Управление доступом остаётся у админа: токен хранится env-переменной, бот лишь
# подсказывает админам из ADMIN_IDS, где его взять (пользователю не светим его в чате).
ACCESS_TEXT = (
    "🔑 <b>Доступ к сайту</b>\n\n"
    "Токен управления вводится один раз на странице «Метрики» и хранится "
    "только в вашем браузере. Без него API отвечает 401, а страницы "
    "показывают «нет данных».\n\n"
    "Где взять токен:\n"
    "• он задаётся переменной <code>CONTROL_TOKEN</code> в окружении "
    "воркера и сайта (Vercel/Netlify или .env на сервере);\n"
    '• сгенерировать новый: <code>python -c "import secrets; '
    'print(secrets.token_urlsafe(32))"</code>\n\n'
    "Как применить: откройте страницу «Метрики», вставьте токен в поле "
    "«🔑 Доступ» и нажмите «Сохранить» — звёзды и кнопки «В эфир» появятся "
    "на «Радиостанциях».\n\n"
    "⚠️ Токен не публиковать и не пересылать в открытом виде: он даёт "
    "управление эфирами любому, у кого он есть."
)


def _admin_ids() -> set[int]:
    # split_ids молча пропускает мусорные части — иначе фильтр токена падал бы на каждом апдейте
    from .config import split_ids

    return split_ids(os.getenv("ADMIN_IDS", ""))


def site_url() -> str:
    """Публичный адрес сайта (для кнопки «Открыть Метрики»); пусто — не задан."""
    return (os.getenv("SITE_URL") or "").strip().rstrip("/")


def access_keyboard() -> dict[str, Any] | None:
    """Клавиатура для ответа «🔑 Доступ»: меню + кнопка-ссылка на «Метрики»,
    если задан SITE_URL (кнопка открывает страницу прямо из Telegram)."""
    kb = main_keyboard()
    url = site_url()
    if url:
        kb["inline_keyboard"].append([{"text": "🌐 Открыть Метрики", "url": f"{url}/metrics"}])
    return kb


def access_text(user_id: int | None) -> str:
    """Ответ «🔑 Доступ»: инструкция + сам токен, но только администраторам.

    Токен управления даёт любой доступ к эфирам, поэтому показываем его лишь
    администраторам из ADMIN_IDS (если список пуст — никому: иначе бот без
    фильтра отдывал бы ключ каждому, кто напишет).
    """
    admins = _admin_ids()
    token = (os.getenv("CONTROL_TOKEN") or "").strip()
    if not admins or user_id is None or user_id not in admins or not token:
        return ACCESS_TEXT
    return (
        ACCESS_TEXT
        + "\n\n<b>Ваш токен управления</b> (только для администраторов):\n"
        + f"<code>{html.escape(token)}</code>"
    )


HELP_TEXT = (
    "Я стримлю интернет-радио в Telegram-эфир, VK и любые RTMP-цели через FFmpeg 24/7.\n\n"
    "/play — запустить всё или конкретную цель: <code>/play tg-main</code>\n"
    "/stop — остановить всё или конкретную\n"
    "/status — состояние целей, аптайм, рестарты\n"
    "/targets — список целей с кнопками ▶️/⏹️\n"
    "/add — добавить цель или сменить ключ: <code>/add имя rtmps://…</code>\n"
    "/remove — удалить цель: <code>/remove имя</code>\n"
    "/radio — список станций с кнопками (или кнопка «Радиостанции»)\n"
    "/source — сменить радио по id: <code>/source rp_main</code> или URL\n"
    "/logs — хвост лога цели: <code>/logs имя</code> или <code>/logs имя 30</code>\n"
    "/summary — краткая сводка: сколько целей в эфире, сумма рестартов, uptime\n"
    "/events — журнал событий: падения, ротации ключей, смены станций (админы)\n"
    "/reload — перечитать targets.json и source.txt с диска\n"
    "/probe — smoke-test каталога станций на воркере (админы)\n"
    "🔑 Доступ — как получить токен для сайта (кнопка в меню)\n\n"
    "⚠️ Один RTMP-ключ — один источник: не запускайте параллельно OBS на тот же ключ.\n"
    "Новый эфир в Telegram = новый ключ: обновите его через /add."
)


def require_controller(ctrl: SyncRemoteController | None) -> SyncRemoteController:
    if ctrl is None:
        raise ControlSyncError(OFFLINE_MESSAGE)
    return ctrl


def _offline_status() -> dict:
    return {
        "source": "воркер не подключён",
        "video_mode": "none",
        "worker_uptime": 0,
        "targets": [],
    }


def _command_and_arg(text: str) -> tuple[str, str]:
    """Разбирает '/play tg-main' → ('/play', 'tg-main'); '/play@bot x' → ('/play', 'x').

    Команда сравнивается целиком (как фильтр Command в aiogram), поэтому
    '/playlist' или '/statuses' не срабатывают как /play и /status.
    """
    head, _, rest = text.partition(" ")
    command = head.split("@", 1)[0].lower()
    return command, rest.strip()


def handle_text_command(text: str, ctrl: SyncRemoteController | None) -> BotReply:
    """Выполняет команду из текста сообщения."""
    text = (text or "").strip()
    if not text:
        return BotReply(HELP_TEXT, main_keyboard())
    command, arg = _command_and_arg(text)

    if command == "/start":
        return BotReply(
            "Привет! Я радио-стример: гоню интернет-радио в Telegram-эфир, VK и любые "
            "RTMP-цели через FFmpeg 24/7.\n\n" + HELP_TEXT,
            main_keyboard(),
        )
    if command == "/help":
        return BotReply(HELP_TEXT, main_keyboard())

    if command == "/status":
        st = ctrl.status() if ctrl else _offline_status()
        return BotReply(format_status(st), main_keyboard())

    if command == "/targets":
        st = ctrl.status() if ctrl else _offline_status()
        return BotReply(format_status(st), targets_keyboard(st))

    if command == "/play":
        name = arg or None
        if name:
            check_name(name)
        c = require_controller(ctrl)
        return BotReply(format_status(c.start(name)), main_keyboard())

    if command == "/stop":
        name = arg or None
        if name:
            check_name(name)
        c = require_controller(ctrl)
        return BotReply(format_status(c.stop(name)), main_keyboard())

    if command == "/add":
        parts = arg.split()
        if len(parts) != 2:
            return BotReply(
                "Формат: <code>/add имя rtmps://…</code>\n"
                "Пример: <code>/add tg-main rtmps://dc4-1.rtmp.t.me/s/1234567890:KEY</code>\n\n"
                "Если цель уже стримится — ключ заменят и перезапустят эфир."
            )
        name, url = parts
        check_name(name)
        check_rtmp(url)
        c = require_controller(ctrl)
        st = c.add_target(name, url)
        return BotReply(f"✅ Цель <b>{html.escape(name)}</b> сохранена.\n\n" + format_status(st))

    if command == "/remove":
        if not arg:
            return BotReply("Формат: <code>/remove имя</code>")
        name = arg
        check_name(name)
        c = require_controller(ctrl)
        c.remove_target(name)
        return BotReply(f"🗑 Цель <b>{html.escape(name)}</b> удалена.")

    if command == "/summary":
        st = ctrl.status() if ctrl else _offline_status()
        return BotReply(format_metrics_summary(st), main_keyboard())

    if command == "/events":
        c = require_controller(ctrl)
        count = 20
        if arg.isdigit():
            count = min(int(arg), 200)
        return BotReply(format_events(c.events(count)), main_keyboard())

    if command == "/version":
        return BotReply(f"📻 tg-radio-streamer <code>{__version__}</code>", main_keyboard())

    if command == "/reload":
        c = require_controller(ctrl)
        return BotReply(
            "🔄 Конфигурация перечитана с диска.\n\n" + format_status(c.reload_from_disk()),
            main_keyboard(),
        )

    if command == "/probe":
        c = require_controller(ctrl)
        result = c.probe_stations()
        stations = result.get("stations") or []
        failures = int(result.get("failures", 0))
        ok_count = len(stations) - failures
        lines = [f"🔍 Каталог: {ok_count}/{len(stations)} потоков доступны."]
        for row in stations:
            if not row.get("ok"):
                lines.append(f"• <code>{row.get('id')}</code>: {row.get('detail', '')[:120]}")
        return BotReply("\n".join(lines), main_keyboard())

    if command == "/logs":
        parts = arg.split()
        if not parts:
            names: list[str] = []
            if ctrl is not None:
                try:
                    names = [str(t.get("name")) for t in ctrl.status().get("targets", []) if t.get("name")]
                except ControlSyncError:
                    names = []
            example = names[0] if names else "tg-main"
            return BotReply(
                "Формат: <code>/logs имя_цели</code>\n"
                f"Пример: <code>/logs {example}</code>\n"
                f"Можно указать число строк: <code>/logs {example} 30</code> (до 50 строк)"
            )
        name = parts[0]
        check_name(name)
        # не переиспользуем имя `lines` (выше в функции это list[str]):
        # разное значение и тип в разных ветках путали mypy
        n_lines = 20
        if len(parts) > 1 and parts[1].isdigit():
            n_lines = min(int(parts[1]), 50)
        c = require_controller(ctrl)
        return BotReply(format_target_log(name, c.target_log(name, n_lines)))

    if command == "/radio":
        st = ctrl.status() if ctrl else _offline_status()
        health = sync_station_health(ctrl)
        return BotReply(
            stations_picker_text(st.get("source", ""), 0),
            stations_keyboard(page=0, current_source=st.get("source", ""), health=health or None),
        )

    if command == "/source":
        if not arg:
            health = sync_station_health(ctrl)
            catalog = effective_catalog_stations_from_health(health) if health else effective_catalog_stations()
            preset_lines = "\n".join(f"• <code>{s.id}</code> — {s.title}" for s in catalog[:8])
            return BotReply(
                f"📻 Каталог из {len(PRESET_SOURCES)} пресетов. "
                "Удобнее: <code>/radio</code> или кнопка «Радиостанции».\n\n"
                f"Примеры:\n{preset_lines}\n…\n\n"
                "Прямой URL: <code>/source https://…</code>"
            )
        url = source_url_for_arg(arg)
        c = require_controller(ctrl)
        st = c.set_source(url)
        return BotReply(format_set_source_reply(arg, url, st))

    return BotReply(
        "Неизвестная команда. Доступны: /start, /help, /status, /targets, "
        "/play, /stop, /add, /remove, /radio, /source, /logs, /summary, /events, /reload, /probe."
    )
