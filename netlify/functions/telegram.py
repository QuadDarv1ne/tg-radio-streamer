# -*- coding: utf-8 -*-
"""Python 3.8-совместимая версия netlify/functions/telegram.py.

Aiogram не запускается на рантайме python3.8 Netlify (StrEnum из 3.11+),
поэтому функция написана на чистом stdlib: принимаем апдейт, шлём ответ
пользователю напрямую через Telegram Bot API (без диспетчера).
"""
import json
import os
import urllib.request

BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET", "")

# ADMIN_IDS: "7300693178,7261037954" -> {7300693178, 7261037954}
def _admin_ids() -> set:
    out = set()
    for part in (os.getenv("ADMIN_IDS", "") or "").replace(" ", "").split(","):
        if part.isdigit():
            out.add(int(part))
    return out


def _tg(method: str, payload: dict) -> None:
    """Вызов Telegram Bot API (fire-and-forget)."""
    url = "https://api.telegram.org/bot%s/%s" % (BOT_TOKEN, method)
    req = urllib.request.Request(url, data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        urllib.request.urlopen(req, timeout=30)
    except Exception:
        pass


HELP_TEXT = (
    "\U0001F4FB tg-radio-streamer \u2014 бот управления стримером.\n"
    "Воркер-стример (FFmpeg) на serverless не работает: функции без "
    "долгоживущих процессов. Полное управление \u2014 из воркера на VPS/ПК "
    "(режим run_local.py) или через CONTROL_URL."
)


def handler(event, context):
    method = (event or {}).get("httpMethod", "GET")
    if method != "POST":
        return {"statusCode": 200, "body": "tg-radio-streamer: ok (py38 webhook)"}

    headers = (event or {}).get("headers") or {}
    secret = ""
    for k, v in headers.items():
        if k.lower() == "x-telegram-bot-api-secret-token":
            secret = str(v)
            break
    if WEBHOOK_SECRET and secret != WEBHOOK_SECRET:
        return {"statusCode": 401, "body": "unauthorized"}

    try:
        update = json.loads(event.get("body") or "{}")
    except Exception:
        return {"statusCode": 200, "body": "ok"}

    msg = update.get("message") or {}
    text = (msg.get("text") or "").strip()
    chat_id = ((msg.get("chat") or {}).get("id"))
    user_id = ((msg.get("from") or {}).get("id"))

    if chat_id is None:
        return {"statusCode": 200, "body": "ok"}

    admins = _admin_ids()
    if admins and user_id not in admins:
        _tg("sendMessage", {"chat_id": chat_id, "text": "Доступ только для администраторов."})
        return {"statusCode": 200, "body": "ok"}

    if text.startswith("/start") or text.startswith("/help"):
        _tg("sendMessage", {"chat_id": chat_id, "text": HELP_TEXT})
    elif text.startswith("/status"):
        _tg("sendMessage", {"chat_id": chat_id,
            "text": "Серверless-режим: стример не управляется отсюда. "
                    "Запустите воркер (run_local.py / VPS) и переключитесь на него."})
    else:
        _tg("sendMessage", {"chat_id": chat_id,
            "text": "Команды в serverless-режиме ограничены: /start, /help, /status."})

    return {"statusCode": 200, "body": "ok"}
