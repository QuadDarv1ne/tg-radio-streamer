"""Vercel: webhook Telegram-бота.

Vercel автоматически публикует api/*.py как serverless-функции; файл с
FastAPI-приложением `app` (ASGI) подхватывается из коробки.

URL вебхука: https://<ваш-проект>.vercel.app/webhook
(rewrite из vercel.json направляет /webhook в /api/index)

Переменные (vercel env add …): TELEGRAM_BOT_TOKEN, ADMIN_IDS, CONTROL_URL,
CONTROL_TOKEN, WEBHOOK_SECRET.
"""
from __future__ import annotations

import logging

from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.types import Update
from fastapi import FastAPI, HTTPException, Request

from bot.config import BotConfig
from bot.controller import make_controller
from bot.handlers import build_dispatcher

logging.basicConfig(level=logging.INFO)

cfg = BotConfig()
cfg.validate()

dp = build_dispatcher(make_controller(cfg))

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


# Vercel-rewrite /webhook -> /api/index передаёт функции ПЕРЕЗАПИСАННЫЙ путь,
# поэтому дублируем маршруты для обоих вариантов пути.
@app.get("/")
@app.get("/health")
@app.get("/api/index")
async def health() -> dict:
    return {"ok": True, "service": "tg-radio-streamer webhook (Vercel)"}


@app.post("/webhook")
@app.post("/api/index")
async def telegram_webhook(request: Request) -> dict:
    if cfg.webhook_secret and request.headers.get("X-Telegram-Bot-Api-Secret-Token", "") != cfg.webhook_secret:
        raise HTTPException(status_code=401, detail="неверный секрет вебхука")
    data = await request.json()
    # Bot создаётся на каждый вызов: aiohttp-сессия привязана к event loop,
    # а serverless-рантайм может дать каждому вызову новый loop
    bot = Bot(cfg.bot_token, default=DefaultBotProperties(parse_mode="HTML"))
    try:
        update = Update.model_validate(data, context={"bot": bot})
        await dp.feed_update(bot, update)
    finally:
        await bot.session.close()
    return {"ok": True}
