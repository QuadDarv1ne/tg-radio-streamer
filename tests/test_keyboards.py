"""Инлайн-клавиатуры."""
from __future__ import annotations

from unittest.mock import MagicMock

from bot.callback_commands import handle_callback
from bot.control_sync import SyncRemoteController
from bot.keyboards import main_keyboard


def test_main_keyboard_has_summary_button() -> None:
    kb = main_keyboard()
    texts = [btn["text"] for row in kb["inline_keyboard"] for btn in row]
    assert "📈 Сводка" in texts
    assert any(btn.get("callback_data") == "sum" for row in kb["inline_keyboard"] for btn in row)
    assert any(btn.get("callback_data") == "rld" for row in kb["inline_keyboard"] for btn in row)


def test_callback_sum_renders_summary() -> None:
    st = {"source": "s", "video_mode": "black", "worker_uptime": 0, "targets": []}
    ctrl = MagicMock(spec=SyncRemoteController)
    ctrl.status.return_value = st
    reply = handle_callback("sum", ctrl)
    assert "📈 Сводка метрик" in reply.text