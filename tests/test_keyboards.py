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
    assert "📻 Радиостанции" in texts
    assert any(btn.get("callback_data") == "rad" for row in kb["inline_keyboard"] for btn in row)


def test_main_keyboard_has_access_button() -> None:
    kb = main_keyboard()
    assert any(btn.get("callback_data") == "acc" for row in kb["inline_keyboard"] for btn in row)
    assert any("Доступ" in btn["text"] for row in kb["inline_keyboard"] for btn in row)


def test_stations_keyboard_pagination() -> None:
    from bot.keyboards import stations_keyboard

    kb0 = stations_keyboard(page=0, current_source="")
    c0 = [btn["callback_data"] for row in kb0["inline_keyboard"] for btn in row]
    assert "r:p:1" in c0
    kb2 = stations_keyboard(
        page=2,
        current_source="https://dfm.hostingradio.ru/dfm128.mp3",
    )
    c2 = [btn["callback_data"] for row in kb2["inline_keyboard"] for btn in row]
    assert "r:s:dfm" in c2
    labels = [btn["text"] for row in kb2["inline_keyboard"] for btn in row]
    assert any(text.startswith("✓") and "DFM" in text for text in labels)


def test_callback_pick_station() -> None:
    from bot.stations import STATION_BY_ID

    url = STATION_BY_ID["rp_main"].url
    st_after = {
        "source": url,
        "video_mode": "image",
        "cover_station": "rp_main",
        "worker_uptime": 1,
        "targets": [],
    }
    ctrl = MagicMock(spec=SyncRemoteController)
    ctrl.set_source.return_value = st_after
    reply = handle_callback("r:s:rp_main", ctrl)
    ctrl.set_source.assert_called_once_with(url)
    assert "Radio Paradise" in reply.text


def test_callback_sum_renders_summary() -> None:
    st = {"source": "s", "video_mode": "black", "worker_uptime": 0, "targets": []}
    ctrl = MagicMock(spec=SyncRemoteController)
    ctrl.status.return_value = st
    reply = handle_callback("sum", ctrl)
    assert "📈 Сводка метрик" in reply.text
