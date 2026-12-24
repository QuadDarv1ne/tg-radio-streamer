"""Netlify Function: webhook Telegram-бота.

URL функции: /.netlify/functions/telegram, а /webhook проксируется туда
редиректом из netlify.toml. Переменные задаются в панели Netlify:
TELEGRAM_BOT_TOKEN, ADMIN_IDS, CONTROL_URL, CONTROL_TOKEN, WEBHOOK_SECRET.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import sys

# Чтобы функция видела пакеты bot/ и streamer/ из корня проекта
# (в бандле Netlify структура каталогов сохраняется).
_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from aiogram import Bot  # noqa: E402
from aiogram.client.default import DefaultBotProperties  # noqa: E402
from aiogram.types import Update  # noqa: E402

from bot.config import BotConfig  # noqa: E402
from bot.controller import make_controller  # noqa: E402
from bot.handlers import build_dispatcher  # noqa: E402

logging.basicConfig(level=logging.INFO)

cfg = BotConfig()
cfg.validate()

dp = build_dispatcher(make_controller(cfg))


def _header(headers: dict, name: str) -> str:
    for key, value in (headers or {}).items():
        if key.lower() == name.lower():
            return str(value)
    return ""


async def _feed(bot: Bot, update: Update) -> None:
    try:
        await dp.feed_update(bot, update)
    finally:
        # сессию aiohttp нужно закрыть до закрытия event loop,
        # иначе следующий вызов функции упадёт на «Event loop is closed»
        await bot.session.close()


def handler(event: dict, context: dict) -> dict:
    """Синхронная Lambda-подобная функция Netlify.

    Bot создаётся на каждый вызов: Netlify может переиспользовать процесс,
    но event loop у каждого вызова свой (asyncio.run), а aiohttp-сессия
    жёстко привязана к тому лупу, в котором была создана.
    """
    method = (event or {}).get("httpMethod", "GET")
    if method != "POST":
        return {"statusCode": 200, "body": "tg-radio-streamer: ok"}

    if cfg.webhook_secret and _header(event.get("headers"), "X-Telegram-Bot-Api-Secret-Token") != cfg.webhook_secret:
        return {"statusCode": 401, "body": "unauthorized"}

    bot = Bot(cfg.bot_token, default=DefaultBotProperties(parse_mode="HTML"))
    try:
        update = Update.model_validate(json.loads(event.get("body") or "{}"), context={"bot": bot})
        asyncio.run(_feed(bot, update))
    except Exception:
        logging.exception("Ошибка обработки апдейта")
        return {"statusCode": 500, "body": "error"}
    return {"statusCode": 200, "body": "ok"}
