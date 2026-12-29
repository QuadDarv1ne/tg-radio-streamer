"""Конфигурация Telegram-бота (переменные окружения / .env)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field

from .control_http import default_control_timeout

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # pragma: no cover
    pass


def split_ids(raw: str) -> set[int]:
    """'123, 456' -> {123, 456}; мусорные части молча пропускаются."""
    result: set[int] = set()
    for part in (raw or "").replace(" ", "").split(","):
        if not part:
            continue
        try:
            result.add(int(part))
        except ValueError:
            continue
    return result


def env_clean(name: str, default: str = "") -> str:
    """os.getenv + срез CR: .env с CRLF-переводами оставляет CR в конце значений,
    и такой токен/URL потом не совпадает с ожидаемым (401, «воркер недоступен»)."""
    return os.getenv(name, default).rstrip("\r").strip()


@dataclass
class BotConfig:
    bot_token: str = field(default_factory=lambda: env_clean("TELEGRAM_BOT_TOKEN"))
    admin_ids: set[int] = field(default_factory=lambda: split_ids(os.getenv("ADMIN_IDS", "")))
    # Адрес стримера-воркера для RemoteController (режим webhook на Vercel/Netlify).
    # Пусто — допустимо только для локального режима run_local.py.
    control_url: str = field(default_factory=lambda: env_clean("CONTROL_URL"))
    control_token: str = field(default_factory=lambda: env_clean("CONTROL_TOKEN"))
    control_timeout: float = field(
        default_factory=lambda: default_control_timeout(
            os.getenv("CONTROL_URL", ""),
            os.getenv("CONTROL_TIMEOUT"),
        )
    )
    # Секрет вебхука: Telegram шлёт его в заголовке X-Telegram-Bot-Api-Secret-Token.
    webhook_secret: str = field(default_factory=lambda: env_clean("WEBHOOK_SECRET"))

    def validate(self) -> None:
        if not self.bot_token:
            raise ValueError("TELEGRAM_BOT_TOKEN не задан (получите токен у @BotFather)")
        # CONTROL_URL может быть пустым: тогда бот отвечает, но сообщает,
        # что воркер не подключён (см. OfflineController в controller.py).
