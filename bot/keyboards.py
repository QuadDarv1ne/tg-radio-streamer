"""Инлайн-клавиатуры в формате Telegram Bot API (dict). Stdlib-only."""
from __future__ import annotations

from typing import Any

from .catalog_health import effective_catalog_stations_from_health
from .station_select import short_station_title
from .stations import effective_catalog_stations, station_for_source

STATIONS_PER_PAGE = 6


def _btn(text: str, callback_data: str) -> dict[str, str]:
    return {"text": text, "callback_data": callback_data}


def main_keyboard() -> dict[str, Any]:
    return {
        "inline_keyboard": [
            [_btn("▶️ Запустить всё", "st:all"), _btn("⏹️ Остановить всё", "sp:all")],
            [_btn("📊 Статус", "stat"), _btn("🎯 Цели", "tg")],
            [_btn("📈 Сводка", "sum"), _btn("🔄 С диска", "rld")],
            [_btn("📻 Радиостанции", "rad")],
        ]
    }


def stations_keyboard(
    *,
    page: int = 0,
    current_source: str = "",
    health: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Список станций с пагинацией; r:s:<id> — выбор, r:p:<n> — страница."""
    stations = (
        effective_catalog_stations_from_health(health)
        if health is not None
        else effective_catalog_stations()
    )
    total = len(stations)
    pages = max(1, (total + STATIONS_PER_PAGE - 1) // STATIONS_PER_PAGE)
    page = max(0, min(page, pages - 1))
    start = page * STATIONS_PER_PAGE
    chunk = stations[start : start + STATIONS_PER_PAGE]
    current = station_for_source(current_source or "")
    cur_id = current.id if current else ""

    rows: list[list[dict[str, str]]] = []
    row: list[dict[str, str]] = []
    for st in chunk:
        mark = "✓ " if st.id == cur_id else ""
        row.append(_btn(f"{mark}{short_station_title(st.id)}", f"r:s:{st.id}"))
        if len(row) >= 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)

    nav: list[dict[str, str]] = []
    if page > 0:
        nav.append(_btn("◀️", f"r:p:{page - 1}"))
    nav.append(_btn(f"· {page + 1}/{pages} ·", f"r:p:{page}"))
    if page < pages - 1:
        nav.append(_btn("▶️", f"r:p:{page + 1}"))
    nav.append(_btn("🏠 Меню", "stat"))
    rows.append(nav)
    return {"inline_keyboard": rows}


def targets_keyboard(st: dict[str, Any]) -> dict[str, Any]:
    rows: list[list[dict[str, str]]] = []
    row: list[dict[str, str]] = []
    for t in st.get("targets", []):
        action = "sp" if t["running"] else "st"
        icon = "⏹️" if t["running"] else "▶️"
        row.append(_btn(f"{icon} {t['name']}", f"{action}:{t['name']}"))
        if len(row) >= 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([_btn("📊 Статус", "stat")])
    return {"inline_keyboard": rows}