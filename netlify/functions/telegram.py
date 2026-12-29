"""Netlify: webhook Telegram-бота (stdlib + bot.sync_dispatch)."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from bot.config import BotConfig, split_ids  # noqa: E402
from bot.control_sync import SyncRemoteController  # noqa: E402
from bot.sync_dispatch import SyncUpdateAction, process_sync_update  # noqa: E402
from bot.tg_api_sync import answer_callback, edit_reply, ensure_bot_menu, send_reply  # noqa: E402

BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET", "")
CONTROL_URL = os.getenv("CONTROL_URL", "").strip()
CONTROL_TOKEN = os.getenv("CONTROL_TOKEN", "").strip()


def _make_controller() -> SyncRemoteController | None:
    if not CONTROL_URL:
        return None
    cfg = BotConfig()
    return SyncRemoteController(CONTROL_URL, CONTROL_TOKEN, timeout=cfg.control_timeout)


def _apply_action(action: SyncUpdateAction) -> None:
    if action.callback_query_id and action.callback_hint:
        answer_callback(
            BOT_TOKEN,
            action.callback_query_id,
            action.callback_hint,
            alert=action.callback_alert,
        )
        return
    if action.register_menu:
        ensure_bot_menu(BOT_TOKEN)
    if not action.reply.text and action.reply.reply_markup is None:
        if action.callback_query_id:
            answer_callback(BOT_TOKEN, action.callback_query_id)
        return
    if action.edit_message_id is not None:
        edit_reply(BOT_TOKEN, action.chat_id, action.edit_message_id, action.reply)
    else:
        send_reply(BOT_TOKEN, action.chat_id, action.reply)
    if action.callback_query_id:
        hint = action.callback_hint
        answer_callback(BOT_TOKEN, action.callback_query_id, hint)


def handler(event, context):
    method = (event or {}).get("httpMethod", "GET")
    if method != "POST":
        return {"statusCode": 200, "body": "tg-radio-streamer: ok (netlify webhook)"}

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

    action = process_sync_update(update, _make_controller(), split_ids(os.getenv("ADMIN_IDS", "")))
    if action is not None:
        _apply_action(action)

    return {"statusCode": 200, "body": "ok"}
