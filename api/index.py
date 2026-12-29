"""Vercel: webhook Telegram-бота (тонкая обёртка над bot.webhook_app)."""

from __future__ import annotations

import logging

from bot.config import BotConfig
from bot.webhook_app import create_webhook_app

logging.basicConfig(level=logging.INFO)

cfg = BotConfig()
app = create_webhook_app(cfg)
