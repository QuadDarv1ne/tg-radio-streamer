"""Вызовы Telegram Bot API через urllib (Netlify, stdlib)."""

from __future__ import annotations

import json
import logging
import urllib.request

from .menu import commands_for_api
from .reply import BotReply

log = logging.getLogger(__name__)

_menu_registered = False


def tg_call(token: str, method: str, payload: dict, *, timeout: float = 30.0) -> bool:
    if not token:
        return False
    url = f"https://api.telegram.org/bot{token}/{method}"
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = json.loads(resp.read().decode("utf-8", errors="replace"))
            return bool(body.get("ok"))
    except Exception:
        log.debug("Telegram API %s failed", method, exc_info=True)
        return False


def ensure_bot_menu(token: str) -> None:
    """Один раз за жизнь serverless-инстанса выставляет меню команд."""
    global _menu_registered
    if _menu_registered:
        return
    if tg_call(token, "setMyCommands", {"commands": commands_for_api()}):
        _menu_registered = True


def send_reply(token: str, chat_id: int, reply: BotReply) -> None:
    tg_call(token, "sendMessage", reply.to_send_payload(chat_id))


def edit_reply(token: str, chat_id: int, message_id: int, reply: BotReply) -> bool:
    ok = tg_call(token, "editMessageText", reply.to_edit_payload(chat_id, message_id))
    if not ok:
        send_reply(token, chat_id, reply)
    return ok


def notify_admins(
    token: str,
    admin_ids: set[int],
    text: str,
    *,
    parse_mode: str = "HTML",
) -> None:
    for chat_id in admin_ids:
        tg_call(
            token,
            "sendMessage",
            {"chat_id": chat_id, "text": text, "parse_mode": parse_mode},
        )


def answer_callback(token: str, callback_query_id: str, text: str | None = None, *, alert: bool = False) -> None:
    payload: dict = {"callback_query_id": callback_query_id}
    if text:
        payload["text"] = text
        payload["show_alert"] = alert
    tg_call(token, "answerCallbackQuery", payload)
