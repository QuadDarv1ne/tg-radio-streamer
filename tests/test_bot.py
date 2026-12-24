"""Тесты бота: форматирование статуса, экранирование, конфиг."""
from __future__ import annotations

from bot.config import split_ids
from bot.handlers import format_status


def test_split_ids_skips_garbage() -> None:
    assert split_ids("123, abc, 456") == {123, 456}
    assert split_ids("") == set()
    assert split_ids(None) == set()  # type: ignore[arg-type]


def test_streamer_split_ids_same_contract() -> None:
    from streamer.config import split_ids as streamer_split_ids

    assert streamer_split_ids("123, abc, 456") == {123, 456}
    assert streamer_split_ids(" 7 ") == {7}


def _status() -> dict:
    return {
        "source": "https://x/?a=1&b=2",
        "video_mode": "black",
        "worker_uptime": 65,
        "targets": [
            {
                "name": "tg",
                "running": True,
                "enabled": True,
                "uptime": 30,
                "restarts": 2,
                "url_masked": "rtmps://x/y:***",
                "last_error": "<bad> & stuff",
            },
            {
                "name": "vk",
                "running": False,
                "enabled": True,
                "uptime": 0,
                "restarts": 0,
                "url_masked": "rtmp://x/live/***",
                "last_error": "",
            },
            {
                "name": "off",
                "running": False,
                "enabled": False,
                "uptime": 0,
                "restarts": 0,
                "url_masked": "rtmp://x/live/***",
                "last_error": "",
            },
        ],
    }


def test_format_status_escapes_html() -> None:
    text = format_status(_status())
    # URL и ошибки из лога ffmpeg экранируются — иначе разметка ломается
    assert "&amp;" in text and "&lt;bad&gt;" in text
    assert "<bad>" not in text
    assert "https://x/?a=1&amp;b=2" in text


def test_format_status_renders_all_target_states() -> None:
    text = format_status(_status())
    assert "▶️ <b>tg</b>" in text and "рестартов: 2" in text
    assert "⏸ <b>vk</b>" in text
    assert "⏹️ <b>off</b>" in text
    assert "1м 5с" in text  # worker_uptime 65


def test_format_status_no_targets() -> None:
    text = format_status({"source": "s", "video_mode": "none", "worker_uptime": 0, "targets": []})
    assert "Целей нет" in text