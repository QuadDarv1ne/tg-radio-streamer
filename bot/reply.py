"""Ответ бота: текст + опциональная клавиатура."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class BotReply:
    text: str
    reply_markup: dict[str, Any] | None = None

    def to_send_payload(self, chat_id: int) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "chat_id": chat_id,
            "text": self.text,
            "parse_mode": "HTML",
        }
        if self.reply_markup is not None:
            payload["reply_markup"] = self.reply_markup
        return payload

    def to_edit_payload(self, chat_id: int, message_id: int) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "chat_id": chat_id,
            "message_id": message_id,
            "text": self.text,
            "parse_mode": "HTML",
        }
        if self.reply_markup is not None:
            payload["reply_markup"] = self.reply_markup
        return payload
