"""Разбор текстовых команд бота (синхронно, для Netlify)."""
from __future__ import annotations

import html

from streamer.version import __version__

from .catalog_health import effective_catalog_stations_from_health, sync_station_health
from .control_sync import ControlSyncError, SyncRemoteController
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
    "/summary — краткая сводка (эфиры, рестарты, uptime)\n"
    "/reload — перечитать targets.json и source.txt с диска\n"
    "/probe — smoke-test каталога станций на воркере (админы)\n\n"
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


def handle_text_command(text: str, ctrl: SyncRemoteController | None) -> BotReply:
    """Выполняет команду из текста сообщения."""
    text = (text or "").strip()
    if not text:
        return BotReply(HELP_TEXT, main_keyboard())

    if text.startswith("/start"):
        return BotReply(
            "Привет! Я радио-стример: гоню интернет-радио в Telegram-эфир, VK и любые "
            "RTMP-цели через FFmpeg 24/7.\n\n"
            + HELP_TEXT,
            main_keyboard(),
        )
    if text.startswith("/help"):
        return BotReply(HELP_TEXT, main_keyboard())

    if text.startswith("/status"):
        st = ctrl.status() if ctrl else _offline_status()
        return BotReply(format_status(st), main_keyboard())

    if text.startswith("/targets"):
        st = ctrl.status() if ctrl else _offline_status()
        return BotReply(format_status(st), targets_keyboard(st))

    if text.startswith("/play"):
        parts = text.split(maxsplit=1)
        name = parts[1].strip() if len(parts) > 1 else None
        if name:
            check_name(name)
        c = require_controller(ctrl)
        return BotReply(format_status(c.start(name)), main_keyboard())

    if text.startswith("/stop"):
        parts = text.split(maxsplit=1)
        name = parts[1].strip() if len(parts) > 1 else None
        if name:
            check_name(name)
        c = require_controller(ctrl)
        return BotReply(format_status(c.stop(name)), main_keyboard())

    if text.startswith("/add"):
        parts = text.split()
        if len(parts) != 3:
            return BotReply(
                "Формат: <code>/add имя rtmps://…</code>\n"
                "Пример: <code>/add tg-main rtmps://dc4-1.rtmp.t.me/s/1234567890:KEY</code>\n\n"
                "Если цель уже стримится — ключ заменят и перезапустят эфир."
            )
        _, name, url = parts
        check_name(name)
        check_rtmp(url)
        c = require_controller(ctrl)
        st = c.add_target(name, url)
        return BotReply(f"✅ Цель <b>{html.escape(name)}</b> сохранена.\n\n" + format_status(st))

    if text.startswith("/remove"):
        parts = text.split(maxsplit=1)
        if len(parts) < 2 or not parts[1].strip():
            return BotReply("Формат: <code>/remove имя</code>")
        name = parts[1].strip()
        check_name(name)
        c = require_controller(ctrl)
        c.remove_target(name)
        return BotReply(f"🗑 Цель <b>{html.escape(name)}</b> удалена.")

    if text.startswith("/summary"):
        st = ctrl.status() if ctrl else _offline_status()
        return BotReply(format_metrics_summary(st), main_keyboard())

    if text.startswith("/version"):
        return BotReply(f"📻 tg-radio-streamer <code>{__version__}</code>", main_keyboard())

    if text.startswith("/reload"):
        c = require_controller(ctrl)
        return BotReply(
            "🔄 Конфигурация перечитана с диска.\n\n" + format_status(c.reload_from_disk()),
            main_keyboard(),
        )

    if text.startswith("/probe"):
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

    if text.startswith("/logs"):
        parts = text.split()
        if len(parts) < 2:
            return BotReply("Формат: <code>/logs имя_цели</code> или <code>/logs имя 30</code> (до 50 строк)")
        name = parts[1]
        check_name(name)
        lines = 20
        if len(parts) > 2 and parts[2].isdigit():
            lines = min(int(parts[2]), 50)
        c = require_controller(ctrl)
        return BotReply(format_target_log(name, c.target_log(name, lines)))

    if text.startswith("/radio"):
        st = ctrl.status() if ctrl else _offline_status()
        health = sync_station_health(ctrl)
        return BotReply(
            stations_picker_text(st.get("source", ""), 0),
            stations_keyboard(page=0, current_source=st.get("source", ""), health=health or None),
        )

    if text.startswith("/source"):
        parts = text.split(maxsplit=1)
        arg = parts[1].strip() if len(parts) > 1 else ""
        if not arg:
            health = sync_station_health(ctrl)
            catalog = (
                effective_catalog_stations_from_health(health)
                if health
                else effective_catalog_stations()
            )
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
        "/play, /stop, /add, /remove, /radio, /source, /logs, /summary, /reload, /probe."
    )