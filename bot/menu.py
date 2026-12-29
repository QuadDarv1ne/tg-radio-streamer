"""Меню команд бота — один список для aiogram, set_webhook и Netlify.

ВАЖНО: модуль не должен импортировать aiogram — его использует stdlib-путь
Netlify (bot.tg_api_sync), где aiogram недоступен.
"""

from __future__ import annotations

# command, description (как в Telegram Bot API)
COMMAND_MENU: tuple[tuple[str, str], ...] = (
    ("play", "▶️ Запустить стрим"),
    ("stop", "⏹️ Остановить"),
    ("status", "📊 Состояние"),
    ("targets", "📡 Цели с кнопками"),
    ("add", "➕ Добавить/обновить цель"),
    ("remove", "🗑 Удалить цель"),
    ("radio", "📻 Список станций"),
    ("source", "📻 Сменить по id/URL"),
    ("logs", "📋 Хвост лога ffmpeg"),
    ("summary", "📈 Сводка метрик"),
    ("events", "🗂 Журнал событий"),
    ("reload", "🔄 Перечитать с диска"),
    ("version", "ℹ️ Версия"),
    ("help", "❓ Помощь"),
)


def commands_for_api() -> list[dict[str, str]]:
    return [{"command": cmd, "description": desc} for cmd, desc in COMMAND_MENU]
