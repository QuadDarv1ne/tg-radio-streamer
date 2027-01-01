"""Клавиатура списка избранного; f:d:<id> — убрать, r:all — весь каталог."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from .keyboards import _btn
from .station_select import short_station_title
from .stations import STATION_BY_ID


def favorites_keyboard(favorite_ids: Iterable[str]) -> dict[str, Any]:
    rows: list[list[dict[str, str]]] = []
    row: list[dict[str, str]] = []
    for sid in favorite_ids:
        st = STATION_BY_ID.get(sid)
        if st is None:
            continue
        row.append(_btn(f"★ {short_station_title(sid)}", f"r:f:{sid}"))
        if len(row) >= 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([_btn("➕ Добавить станцию", "rad"), _btn("🏠 Меню", "stat")])
    return {"inline_keyboard": rows}


def favorites_empty_keyboard() -> dict[str, Any]:
    return {
        "inline_keyboard": [
            [_btn("➕ Выбрать станцию", "rad")],
            [_btn("🏠 Меню", "stat")],
        ]
    }
