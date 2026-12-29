"""Тесты aiogram-обработчиков избранного (путь Vercel webhook).

Ловушка, которую ловит этот файл: колбэки r:fv / r:f:<id> и звёзды в
stations_keyboard были зарегистрированы только в sync-пути
(bot/callback_commands.py, Netlify), а в aiogram-роутере (handlers.py,
основной прод через Vercel) их не было — звёзды не работали.
"""

from __future__ import annotations

from typing import Any

import pytest
from bot.favorites_kb import favorites_empty_keyboard, favorites_keyboard
from bot.handlers import (
    cb_favorites_open,
    cb_station_favorite,
    cb_stations_open,
    stations_keyboard,
)
from bot.stations import STATIONS


class _FakeController:
    """Достаточно Controller API для хендлеров избранного."""

    def __init__(self, favs: set[str] | None = None) -> None:
        self.favs = set(favs) if favs is not None else set()
        self.toggled: list[str] = []
        self.fail_favorites = False

    async def status(self) -> dict[str, Any]:
        return {"source": "https://stream.radioparadise.com/aac-320", "targets": []}

    async def favorites(self) -> list[str]:
        if self.fail_favorites:
            from bot.controller import ControllerError

            raise ControllerError("воркер недоступен")
        return [sid for sid in (st.id for st in STATIONS) if sid in self.favs]

    async def toggle_favorite(self, station_id: str) -> dict[str, Any]:
        self.toggled.append(station_id)
        if station_id in self.favs:
            self.favs.discard(station_id)
            added = False
        else:
            self.favs.add(station_id)
            added = True
        return {"ok": True, "added": added}

    async def station_health(self) -> dict[str, Any]:
        return {"ok": True, "health": {}}


class _FakeMessage:
    def __init__(self) -> None:
        self.edits: list[tuple[str, Any]] = []

    async def edit_text(self, text: str, reply_markup: Any = None) -> None:
        self.edits.append((text, reply_markup))

    async def answer(self, text: str, reply_markup: Any = None) -> None:
        self.edits.append((text, reply_markup))


class _FakeCallback:
    def __init__(self, data: str) -> None:
        self.data = data
        self.message = _FakeMessage()
        self.answers: list[str] = []

    async def answer(self, text: str = "", show_alert: bool = False) -> None:
        self.answers.append(text)


def _kb_ids(markup: Any) -> list[str]:
    # InlineKeyboardMarkup даёт объекты InlineKeyboardButton (не dict)
    return [
        btn.callback_data
        for row in markup.inline_keyboard
        for btn in row
        if btn.callback_data and btn.callback_data.startswith(("r:f:", "r:s:"))
    ]


def _kb_datas(markup: Any) -> list[str]:
    return [btn.callback_data for row in markup.inline_keyboard for btn in row if btn.callback_data]


@pytest.mark.anyio
async def test_cb_station_favorite_toggles_and_redraws() -> None:
    ctrl = _FakeController()
    cb = _FakeCallback("r:f:evropa_plus")
    await cb_station_favorite(cb, ctrl)  # type: ignore[arg-type]
    assert ctrl.toggled == ["evropa_plus"]
    assert cb.message.edits, "список станций должен перерисоваться"
    text, markup = cb.message.edits[0]
    assert "r:f:evropa_plus" in _kb_ids(markup)
    assert cb.answers and "★" in cb.answers[0]


@pytest.mark.anyio
async def test_cb_station_favorite_unknown_station() -> None:
    ctrl = _FakeController()
    cb = _FakeCallback("r:f:no_such")
    await cb_station_favorite(cb, ctrl)  # type: ignore[arg-type]
    assert not ctrl.toggled
    assert cb.answers == ["Неизвестная станция"]


@pytest.mark.anyio
async def test_cb_favorites_open_non_empty() -> None:
    ctrl = _FakeController({"chanson"})
    cb = _FakeCallback("r:fv")
    await cb_favorites_open(cb, ctrl)  # type: ignore[arg-type]
    text, markup = cb.message.edits[0]
    assert "Избранные станции" in text
    ids = _kb_ids(markup)
    assert "r:f:chanson" in ids


@pytest.mark.anyio
async def test_cb_favorites_open_empty_shows_hint() -> None:
    ctrl = _FakeController(set())
    cb = _FakeCallback("r:fv")
    await cb_favorites_open(cb, ctrl)  # type: ignore[arg-type]
    text, markup = cb.message.edits[0]
    assert "Избранных пока нет" in text
    # пустая клавиатура ведёт в каталог
    assert "rad" in _kb_datas(markup)


@pytest.mark.anyio
async def test_cb_stations_open_shows_stars_and_favorites_screen() -> None:
    ctrl = _FakeController({"evropa_plus"})
    cb = _FakeCallback("rad")
    await cb_stations_open(cb, ctrl)  # type: ignore[arg-type]
    _, markup = cb.message.edits[0]
    datas = _kb_datas(markup)
    assert "r:fv" in datas, "кнопка экрана избранного"
    assert "r:f:evropa_plus" in datas, "звезда у избранной станции"
    # избранные вверху: первая станция — evropa_plus
    first_station = next(d for d in datas if d.startswith("r:s:"))
    assert first_station == "r:s:evropa_plus"


@pytest.mark.anyio
async def test_stations_keyboard_wraps_favorites() -> None:
    ctrl = _FakeController({"evropa_plus"})
    markup = stations_keyboard(await ctrl.status(), 0, favorites=set(await ctrl.favorites()))
    datas = _kb_ids(markup)
    assert "r:f:evropa_plus" in datas


@pytest.mark.anyio
async def test_favorites_safe_swallows_controller_error() -> None:
    ctrl = _FakeController()
    ctrl.fail_favorites = True
    cb = _FakeCallback("rad")
    await cb_stations_open(cb, ctrl)  # type: ignore[arg-type]
    assert cb.message.edits, "при недоступном воркере список всё равно открывается"


def test_favorites_keyboards_shapes() -> None:
    kb = favorites_keyboard(["evropa_plus", "chanson"])
    datas = [btn["callback_data"] for row in kb["inline_keyboard"] for btn in row]
    assert datas == ["r:f:evropa_plus", "r:f:chanson", "rad", "stat"]
    kb_empty = favorites_empty_keyboard()
    datas = [btn["callback_data"] for row in kb_empty["inline_keyboard"] for btn in row]
    assert datas == ["rad", "stat"]


@pytest.mark.anyio
async def test_cb_access_replies_with_token_instructions() -> None:
    """Кнопка «🔑 Доступ» (aiogram-путь) отвечает инструкцией и не зовёт воркер."""
    from bot.handlers import cb_access

    cb = _FakeCallback("acc")
    await cb_access(cb)  # type: ignore[arg-type]
    text, markup = cb.message.edits[0]
    assert "Доступ к сайту" in text
    assert "CONTROL_TOKEN" in text
    assert any(btn.callback_data == "stat" for row in markup.inline_keyboard for btn in row), (
        "кнопка возврата в меню на месте"
    )
