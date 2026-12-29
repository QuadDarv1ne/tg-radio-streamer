"""FastAPI-приложение webhook-бота (Vercel и любой ASGI-хостинг)."""

from __future__ import annotations

import asyncio
import logging

from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.types import Update
from fastapi import FastAPI, HTTPException, Request
from streamer.version import __version__

from .config import BotConfig
from .controller import make_controller
from .handlers import build_dispatcher
from .site_api import add_site_routes
from .worker_monitor import probe_worker

log = logging.getLogger(__name__)


def create_webhook_app(cfg: BotConfig | None = None) -> FastAPI:
    """Собирает FastAPI с маршрутами /health и POST /webhook."""
    cfg = cfg or BotConfig()
    cfg.validate()
    controller = make_controller(cfg)
    dp = build_dispatcher(controller)

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    service = "tg-radio-streamer webhook"
    add_site_routes(app, cfg, controller)

    @app.get("/")
    @app.get("/health")
    @app.get("/api/index")
    async def health() -> dict:
        payload: dict = {"ok": True, "service": service, "version": __version__, "worker": None}
        if cfg.control_url:
            try:
                result = await asyncio.to_thread(
                    probe_worker,
                    cfg.control_url,
                    cfg.control_token,
                    expect_running=False,
                    strict_health=False,
                    timeout=min(cfg.control_timeout, 25.0),
                )
                # Прокидываем на сайт всё, что есть в /health воркера: счётчики
                # эфиров, версию, uptime и ресурсы хоста (CPU/RAM/диск/GPU).
                payload["worker"] = {
                    "ok": result.ok,
                    "message": result.message,
                    "version": result.data.get("version"),
                    "running_streams": result.data.get("running_streams"),
                    "targets_total": result.data.get("targets_total"),
                    "worker_uptime": result.data.get("worker_uptime"),
                    "resources": result.data.get("resources"),
                }
            except Exception as exc:  # noqa: BLE001
                payload["worker"] = {"ok": False, "message": str(exc)[:200]}
        return payload

    @app.post("/webhook")
    @app.post("/api/index")
    async def telegram_webhook(request: Request) -> dict:
        if cfg.webhook_secret and request.headers.get("X-Telegram-Bot-Api-Secret-Token", "") != cfg.webhook_secret:
            raise HTTPException(status_code=401, detail="неверный секрет вебхука")
        try:
            data = await request.json()
        except Exception as exc:  # noqa: BLE001
            log.warning("webhook: невалидный JSON: %s", exc)
            return {"ok": True}
        bot = Bot(cfg.bot_token, default=DefaultBotProperties(parse_mode="HTML"))
        try:
            update = Update.model_validate(data, context={"bot": bot})
            await dp.feed_update(bot, update)
        except Exception:
            # 200, иначе Telegram бесконечно ретраит; ошибка уже в on_error / логах
            log.exception("webhook: сбой обработки update_id=%s", data.get("update_id"))
        finally:
            await bot.session.close()
        return {"ok": True}

    return app
