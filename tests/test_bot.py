"""Тесты бота: форматирование статуса, экранирование, конфиг."""

from __future__ import annotations

from bot.config import split_ids
from bot.handlers import format_status
from bot.stations import STATION_BY_ID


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


def test_admin_ids_ignores_garbage(monkeypatch) -> None:
    """Мусор в ADMIN_IDS не должен ронять AdminFilter на каждом апдейте."""
    import bot.handlers as handlers_mod

    monkeypatch.setenv("ADMIN_IDS", "123, abc, 456")
    assert handlers_mod._admin_ids() == {123, 456}
    monkeypatch.setenv("ADMIN_IDS", "abc")
    assert handlers_mod._admin_ids() == set()


def test_cmd_source_escapes_url() -> None:
    """URL с & и < не должен ломать HTML-разметку ответа бота."""
    import asyncio

    from bot.handlers import cmd_source

    class _Message:
        def __init__(self) -> None:
            self.answers: list[str] = []

        async def answer(self, text: str, **kwargs) -> None:
            self.answers.append(text)

    class _Controller:
        async def set_source(self, url: str) -> dict:
            return {"source": url, "video_mode": "black", "worker_uptime": 0, "targets": []}

    class _Command:
        args = "https://x/stream?a=1&b=<2>"

    msg = _Message()
    asyncio.run(cmd_source(msg, _Command(), _Controller()))
    assert "a=1&amp;b=&lt;2&gt;" in msg.answers[0]
    assert "a=1&b=<2>" not in msg.answers[0]


def test_format_status_includes_station_name() -> None:
    dfm = STATION_BY_ID["dfm"]
    text = format_status(
        {
            "source": dfm.url,
            "video_mode": "image",
            "cover_station": "dfm",
            "worker_uptime": 0,
            "targets": [],
        }
    )
    assert "dfm" in text and "DFM" in text
    assert "статичная картинка" in text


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


def test_on_error_telegram_network_error_not_internal() -> None:
    """Сетевой сбой до api.telegram.org — не «внутренняя ошибка»: /summary падал
    с пугающим текстом, хотя сама команда посчиталась нормально."""
    import asyncio
    from types import SimpleNamespace

    from aiogram.exceptions import TelegramNetworkError
    from bot.handlers import on_error

    class _Message:
        def __init__(self) -> None:
            self.answers: list[str] = []

        async def answer(self, text: str, **kwargs) -> None:
            self.answers.append(text)

    msg = _Message()
    event = SimpleNamespace(
        exception=TelegramNetworkError(method=None, message="Connection reset by peer"),
        update=SimpleNamespace(message=msg, callback_query=None),
    )
    asyncio.run(on_error(event))
    assert msg.answers, "пользователь должен получить ответ"
    assert "Telegram временно недоступен" in msg.answers[0]
    assert "Внутренняя ошибка" not in msg.answers[0]


def test_on_error_generic_still_internal() -> None:
    import asyncio
    from types import SimpleNamespace

    from bot.handlers import on_error

    class _Message:
        def __init__(self) -> None:
            self.answers: list[str] = []

        async def answer(self, text: str, **kwargs) -> None:
            self.answers.append(text)

    msg = _Message()
    event = SimpleNamespace(
        exception=RuntimeError("boom"),
        update=SimpleNamespace(message=msg, callback_query=None),
    )
    asyncio.run(on_error(event))
    assert "Внутренняя ошибка" in msg.answers[0]


def test_on_error_callback_answers_query_not_message() -> None:
    """Ошибка в колбэке: кнопка получает alert-ответ (иначе крутится до таймаута),
    отдельное сообщение не шлётся."""
    import asyncio
    from types import SimpleNamespace

    from bot.controller import ControllerError
    from bot.handlers import on_error

    class _Callback:
        def __init__(self) -> None:
            self.answers: list[tuple[str, bool]] = []

        async def answer(self, text: str, show_alert: bool = False) -> None:
            self.answers.append((text, show_alert))

    class _Message:
        def __init__(self) -> None:
            self.answers: list[str] = []

        async def answer(self, text: str, **kwargs) -> None:
            self.answers.append(text)

    cq = _Callback()
    msg = _Message()
    event = SimpleNamespace(
        exception=ControllerError("воркер недоступен"),
        update=SimpleNamespace(message=msg, callback_query=cq),
    )
    asyncio.run(on_error(event))
    assert cq.answers, "колбэк-кнопка должна получить ответ"
    text, alert = cq.answers[0]
    assert "воркер недоступен" in text
    assert alert is True
    assert not msg.answers, "отдельное сообщение при колбэке не нужно"


def test_on_error_callback_answer_failure_does_not_raise() -> None:
    """Если Telegram сам отказал на answer_callback_query — on_error не падает."""
    import asyncio
    from types import SimpleNamespace

    from bot.handlers import on_error

    class _BadCallback:
        async def answer(self, text: str, show_alert: bool = False) -> None:
            raise RuntimeError("query is too old")

    event = SimpleNamespace(
        exception=RuntimeError("boom"),
        update=SimpleNamespace(message=None, callback_query=_BadCallback()),
    )
    assert asyncio.run(on_error(event)) is True


def test_cmd_logs_hint_uses_real_target_name() -> None:
    """Подсказка /logs подставляет реальную цель воркера, а не выдуманную tg-main."""
    import asyncio

    from bot.handlers import cmd_logs

    class _Message:
        def __init__(self) -> None:
            self.answers: list[str] = []

        async def answer(self, text: str, **kwargs) -> None:
            self.answers.append(text)

    class _Controller:
        async def status(self) -> dict:
            return {"targets": [{"name": "hizhina"}, {"name": "zametki"}]}

    class _Command:
        args = ""

    msg = _Message()
    asyncio.run(cmd_logs(msg, _Command(), _Controller()))
    assert "/logs hizhina" in msg.answers[0]
    assert "tg-main" not in msg.answers[0]
