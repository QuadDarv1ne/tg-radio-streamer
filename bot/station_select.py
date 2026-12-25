"""Выбор радиостанции для стрима (кнопки и /source)."""
from __future__ import annotations

import html

from .stations import STATION_BY_ID, station_for_source
from .status_format import format_status


def short_station_title(station_id: str) -> str:
    st = STATION_BY_ID[station_id]
    title = st.title
    if "·" in title:
        title = title.split("·", 1)[-1].strip()
    if len(title) > 22:
        title = title[:21] + "…"
    return title


def stations_picker_text(current_source: str = "", page: int = 0) -> str:
    cur = station_for_source(current_source)
    cur_line = f"Сейчас: <b>{html.escape(cur.title)}</b>\n\n" if cur else "Выберите станцию для эфира:\n\n"
    return (
        "📻 <b>Радиостанции</b>\n"
        f"{cur_line}"
        f"Страница {page + 1}. Нажмите станцию — поток на стриме сменится, "
        "идущие цели перезапустятся с новым источником."
    )


def format_source_picked(station_id: str, status: dict) -> str:
    st = STATION_BY_ID[station_id]
    cover = status.get("cover_station") == station_id
    extra = "\n🖼 Обложка на видео включена." if cover else ""
    return (
        f"📻 Источник: <b>{html.escape(st.title)}</b> "
        f"(<code>{html.escape(station_id)}</code>){extra}\n\n"
        + format_status(status)
    )