"""Меню команд и синхронный Telegram API."""

from __future__ import annotations

import json
from unittest.mock import patch

from bot import tg_api_sync
from bot.menu import COMMAND_MENU, commands_for_api
from bot.reply import BotReply


def test_commands_for_api_matches_menu() -> None:
    api = commands_for_api()
    assert len(api) == len(COMMAND_MENU)
    assert api[0]["command"] == "play"


def test_bot_reply_edit_payload() -> None:
    reply = BotReply("hi", {"inline_keyboard": []})
    payload = reply.to_edit_payload(1, 99)
    assert payload["chat_id"] == 1
    assert payload["message_id"] == 99
    assert payload["text"] == "hi"


def test_ensure_bot_menu_once() -> None:
    tg_api_sync._menu_registered = False
    body = json.dumps({"ok": True}).encode()

    class _Resp:
        def read(self) -> bytes:
            return body

        def __enter__(self):
            return self

        def __exit__(self, *args) -> None:
            return None

    with patch("urllib.request.urlopen", return_value=_Resp()) as mock_open:
        tg_api_sync.ensure_bot_menu("token")
        tg_api_sync.ensure_bot_menu("token")
    assert mock_open.call_count == 1
    tg_api_sync._menu_registered = False
