"""Разбор Telegram Update для serverless без aiogram (Netlify)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .callback_commands import handle_callback
from .control_sync import ControlSyncError, SyncRemoteController
from .reply import BotReply
from .text_commands import handle_text_command


@dataclass(frozen=True)
class SyncUpdateAction:
    """Действия, которые webhook-функция выполняет через Telegram Bot API."""

    chat_id: int
    reply: BotReply
    edit_message_id: int | None = None
    callback_query_id: str | None = None
    callback_hint: str | None = None
    callback_alert: bool = False
    register_menu: bool = False


def process_sync_update(
    update: dict[str, Any],
    ctrl: SyncRemoteController | None,
    admins: set[int],
) -> SyncUpdateAction | None:
    """Возвращает None, если отвечать не нужно (пустой апдейт, не текст)."""
    cb = update.get("callback_query") or {}
    if cb:
        return _from_callback(cb, ctrl, admins)

    msg = update.get("message") or {}
    text = (msg.get("text") or "").strip()
    chat_id = (msg.get("chat") or {}).get("id")
    user_id = (msg.get("from") or {}).get("id")
    if chat_id is None:
        return None
    if not _allowed(user_id, admins):
        return SyncUpdateAction(
            chat_id=chat_id,
            reply=BotReply("Доступ только для администраторов."),
        )
    if not text:
        return None
    register_menu = text.startswith("/start")
    try:
        reply = handle_text_command(text, ctrl)
    except (ControlSyncError, ValueError) as exc:
        reply = BotReply(f"⚠️ {exc}")
    return SyncUpdateAction(chat_id=chat_id, reply=reply, register_menu=register_menu)


def _from_callback(
    cb: dict[str, Any],
    ctrl: SyncRemoteController | None,
    admins: set[int],
) -> SyncUpdateAction | None:
    user_id = (cb.get("from") or {}).get("id")
    chat_id = ((cb.get("message") or {}).get("chat") or {}).get("id")
    message_id = (cb.get("message") or {}).get("message_id")
    cb_id = cb.get("id")
    if chat_id is None:
        return None
    if not _allowed(user_id, admins):
        return SyncUpdateAction(
            chat_id=chat_id,
            reply=BotReply(""),
            callback_query_id=str(cb_id) if cb_id else None,
            callback_hint="Только для админов.",
            callback_alert=True,
        )
    try:
        reply = handle_callback(cb.get("data") or "", ctrl, user_id=user_id)
    except (ControlSyncError, ValueError) as exc:
        reply = BotReply(f"⚠️ {exc}")
    return SyncUpdateAction(
        chat_id=chat_id,
        reply=reply,
        edit_message_id=message_id,
        callback_query_id=str(cb_id) if cb_id else None,
    )


def _allowed(user_id: int | None, admins: set[int]) -> bool:
    if not admins:
        return True
    return user_id is not None and user_id in admins
