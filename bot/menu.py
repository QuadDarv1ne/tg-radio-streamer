"""Меню команд бота — один список для aiogram, set_webhook и Netlify."""
from __future__ import annotations

from aiogram.types import BotCommand

# command, description (как в Telegram Bot API)
COMMAND_MENU: tuple[tuple[str, str], ...] = (
    ("play", "▶️ Запустить стрим"),
    ("stop", "⏹️ Остановить"),
    ("status", "📊 Состояние"),
    ("targets", "🎯 Цели с кнопками"),
    ("add", "➕ Добавить/обновить цель"),
    ("remove", "🗑 Удалить цель"),
    ("radio", "📻 Список станций"),
    ("source", "📻 Сменить по id/URL"),
    ("logs", "📋 Хвост лога ffmpeg"),
    ("summary", "📈 Сводка метрик"),
    ("reload", "🔄 Перечитать с диска"),
    ("version", "ℹ️ Версия"),
    ("help", "❓ Помощь"),
)

BOT_MENU: list[BotCommand] = [
    BotCommand(command=cmd, description=desc) for cmd, desc in COMMAND_MENU
]


def commands_for_api() -> list[dict[str, str]]:
    return [{"command": cmd, "description": desc} for cmd, desc in COMMAND_MENU]