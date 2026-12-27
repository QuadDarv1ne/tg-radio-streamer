"""Выбор радиостанции для стрима (кнопки и /source)."""
from __future__ import annotations

import html

from .presets import PRESET_SOURCES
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
        "📻 <b>Радиостанции</b> (проверенный каталог)\n"
        f"{cur_line}"
        f"Страница {page + 1}. Вверху — HQ AAC (Radio Paradise). "
        "Перед эфиром поток проверяется; битые ссылки не включатся.\n"
        "Нажмите станцию — идущие цели перезапустятся с новым источником.\n"
        "☆ под названием — выбор; ★ Избранные внизу — ваш список (добавляется через экран ⭐)."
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


def source_url_for_arg(arg: str) -> str:
    from .retunefm import is_retunefm_station_page, resolve_retunefm_page

    key = (arg or "").strip()
    if is_retunefm_station_page(key):
        stream, _ = resolve_retunefm_page(key)
        return stream
    return PRESET_SOURCES.get(key, (None, key))[1]


def station_id_for_source_arg(arg: str, url: str) -> str | None:
    """Id для ответа после /source: пресет, алиас paradise или совпадение по URL."""
    if arg in STATION_BY_ID:
        return arg
    if arg == "paradise":
        return "rp_aac"
    if arg in PRESET_SOURCES:
        st = station_for_source(url)
        return st.id if st else None
    st = station_for_source(url)
    return st.id if st else None


def format_set_source_reply(arg: str, url: str, status: dict) -> str:
    station_id = station_id_for_source_arg(arg, url)
    if station_id and station_id in STATION_BY_ID:
        return format_source_picked(station_id, status)
    return (
        f"📻 Источник: <code>{html.escape(url)}</code>\nИдущие стримы перезапущены.\n\n"
        + format_status(status)
    )