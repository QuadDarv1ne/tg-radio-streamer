"""Локальный режим "всё в одном процессе": бот (long polling) + FFmpeg-стример.

Запуск:
    python run_local.py

Это самый простой способ: не нужен ни webhook, ни белый IP, ни control API.
Бот сам опрашивает Telegram, стример живёт рядом в том же процессе.
"""
from __future__ import annotations

import asyncio
import logging

from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from bot.config import BotConfig
from bot.controller import LocalController
from bot.handlers import build_dispatcher, register_bot_menu
from streamer.asyncio_util import install_windows_asyncio_log_filter, install_windows_proactor_exception_handler
from streamer.config import WorkerConfig
from streamer.worker import StreamerWorker


async def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
    )
    install_windows_asyncio_log_filter()
    log = logging.getLogger("run_local")
    bcfg = BotConfig()
    if not bcfg.bot_token:
        raise SystemExit("TELEGRAM_BOT_TOKEN не задан (см. .env.example)")
    if not bcfg.admin_ids:
        log.warning("ADMIN_IDS пуст — бот отвечает всем, кто напишет ему в Telegram")

    install_windows_proactor_exception_handler(asyncio.get_running_loop())
    worker = StreamerWorker(WorkerConfig())
    await worker._resolve_encoder()
    await worker._ensure_source_available_async()
    # probe_admins тянет сеть — не блокируем autostart стримов
    await worker.autostart()

    bot = Bot(bcfg.bot_token, default=DefaultBotProperties(parse_mode="HTML"))
    dp = build_dispatcher(LocalController(worker))
    try:
        await register_bot_menu(bot)
        await worker.notifier.probe_admins()
    except Exception as exc:
        log.warning("Telegram недоступен (%s) — бот не сможет писать в чат", exc)

    logging.info("Бот запущен (long polling). Ctrl+C — остановка бота и стримов.")
    watchdog_task = asyncio.create_task(worker.watchdog())
    data_watch_task = asyncio.create_task(worker.watch_data_files())
    probe_task = asyncio.create_task(worker.watch_station_probe())
    try:
        await dp.start_polling(bot)
    finally:
        for task in (watchdog_task, data_watch_task, probe_task):
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        await worker.shutdown()
        await bot.session.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
