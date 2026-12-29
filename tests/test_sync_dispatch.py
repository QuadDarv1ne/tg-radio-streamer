"""bot.sync_dispatch — разбор апдейтов для Netlify."""

from __future__ import annotations

from unittest.mock import MagicMock

from bot.control_sync import SyncRemoteController
from bot.sync_dispatch import process_sync_update


def test_message_start_sets_register_menu() -> None:
    action = process_sync_update(
        {"message": {"chat": {"id": 1}, "from": {"id": 2}, "text": "/start"}},
        None,
        {2},
    )
    assert action is not None
    assert action.register_menu is True
    assert "Привет" in action.reply.text


def test_callback_denied_alert() -> None:
    action = process_sync_update(
        {
            "callback_query": {
                "id": "cb1",
                "from": {"id": 99},
                "data": "stat",
                "message": {"chat": {"id": 1}, "message_id": 5},
            }
        },
        None,
        {1},
    )
    assert action is not None
    assert action.callback_alert is True
    assert action.callback_hint == "Только для админов."


def test_callback_stat_edits_message() -> None:
    st = {"source": "s", "video_mode": "black", "worker_uptime": 0, "targets": []}
    ctrl = MagicMock(spec=SyncRemoteController)
    ctrl.status.return_value = st
    action = process_sync_update(
        {
            "callback_query": {
                "id": "cb2",
                "from": {"id": 1},
                "data": "stat",
                "message": {"chat": {"id": 10}, "message_id": 7},
            }
        },
        ctrl,
        {1},
    )
    assert action is not None
    assert action.edit_message_id == 7
    assert action.chat_id == 10


def test_message_radio_opens_station_keyboard() -> None:
    st = {
        "source": "https://dfm.hostingradio.ru:8000/dfm128.mp3",
        "video_mode": "image",
        "worker_uptime": 0,
        "targets": [],
    }
    ctrl = MagicMock(spec=SyncRemoteController)
    ctrl.status.return_value = st
    action = process_sync_update(
        {"message": {"chat": {"id": 1}, "from": {"id": 1}, "text": "/radio"}},
        ctrl,
        {1},
    )
    assert action is not None
    assert "Радиостанции" in action.reply.text
    assert action.reply.reply_markup is not None
    keys = [b["callback_data"] for row in action.reply.reply_markup["inline_keyboard"] for b in row]
    assert any(k.startswith("r:s:") for k in keys)
    assert "r:p:1" in keys
