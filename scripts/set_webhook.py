"""Установка вебхука Telegram + меню команд для бота на Vercel/Netlify.

Примеры:
    python scripts/set_webhook.py https://my-bot.vercel.app
    python scripts/set_webhook.py https://mysite.netlify.app --secret уже_созданный_секрет

Скрипт печатает секрет: сохраните его в переменную WEBHOOK_SECRET на платформе,
иначе Telegram получит 401 на каждый апдейт.
"""
from __future__ import annotations

import argparse
import asyncio
import os
import secrets
import sys

from aiogram import Bot
from aiogram.types import BotCommand

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)

try:  # подхватываем .env из корня репозитория
    from dotenv import load_dotenv

    load_dotenv(os.path.join(_ROOT, ".env"))
except ImportError:  # pragma: no cover
    pass

from bot.menu import COMMAND_MENU  # noqa: E402


async def delete_webhook() -> None:
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    if not token:
        sys.exit("TELEGRAM_BOT_TOKEN не задан")
    bot = Bot(token)
    await bot.delete_webhook(drop_pending_updates=True)
    info = await bot.get_webhook_info()
    print("Вебхук удалён. url =", info.url or "(пусто)")
    await bot.session.close()


async def run(base: str, path: str, secret: str, drop: bool) -> None:
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    if not token:
        sys.exit("TELEGRAM_BOT_TOKEN не задан (экспортируйте переменную или заполните .env и source .env)")

    url = base.rstrip("/") + path
    bot = Bot(token)
    await bot.set_my_commands(
        [BotCommand(command=cmd, description=desc) for cmd, desc in COMMAND_MENU]
    )
    await bot.set_webhook(
        url=url,
        secret_token=secret,
        allowed_updates=["message", "callback_query"],
        drop_pending_updates=drop,
    )
    info = await bot.get_webhook_info()
    print("Вебхук установлен:")
    print(f"  url         = {info.url}")
    print(f"  в очереди   = {info.pending_update_count}")
    print(f"  последняя ошибка = {info.last_error_message or 'нет'}")
    print(f"\nСекрет сохраните в переменную WEBHOOK_SECRET:\n  {secret}")
    await bot.session.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("url", nargs="?", help="Базовый URL деплоя, например https://my-bot.vercel.app")
    parser.add_argument("--path", default="/webhook", help="Путь вебхука (по умолчанию /webhook)")
    parser.add_argument("--secret", default=None, help="Секрет вебхука; если не задан — будет сгенерирован")
    parser.add_argument("--drop", action="store_true", help="Не доставлять накопившиеся апдейты")
    parser.add_argument("--delete", action="store_true", help="Удалить вебхук (переход на long polling)")
    args = parser.parse_args()
    if args.delete:
        asyncio.run(delete_webhook())
        return
    if not args.url:
        parser.error("укажите url деплоя или --delete")
    secret = args.secret or secrets.token_urlsafe(24)
    asyncio.run(run(args.url, args.path, secret, args.drop))


if __name__ == "__main__":
    main()
