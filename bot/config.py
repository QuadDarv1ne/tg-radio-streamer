"""Конфигурация Telegram-бота (переменные окружения / .env)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field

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


@dataclass
class BotConfig:
    bot_token: str = field(default_factory=lambda: os.getenv("TELEGRAM_BOT_TOKEN", ""))
    admin_ids: set[int] = field(default_factory=lambda: split_ids(os.getenv("ADMIN_IDS", "")))
    # Адрес стримера-воркера для RemoteController (режим webhook на Vercel/Netlify).
    # Пусто — допустимо только для локального режима run_local.py.
    control_url: str = field(default_factory=lambda: os.getenv("CONTROL_URL", ""))
    control_token: str = field(default_factory=lambda: os.getenv("CONTROL_TOKEN", ""))
    # Секрет вебхука: Telegram шлёт его в заголовке X-Telegram-Bot-Api-Secret-Token.
    webhook_secret: str = field(default_factory=lambda: os.getenv("WEBHOOK_SECRET", ""))

    def validate(self) -> None:
        if not self.bot_token:
            raise ValueError("TELEGRAM_BOT_TOKEN не задан (получите токен у @BotFather)")
        if not self.control_url:
            raise ValueError(
                "CONTROL_URL не задан: боту в режиме webhook нужен адрес стримера-воркера "
                "(например http://111.22.33.44:8080). Для локального режима используйте run_local.py"
            )
