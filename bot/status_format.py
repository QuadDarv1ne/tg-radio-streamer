"""Форматирование статуса воркера для Telegram (HTML)."""
from __future__ import annotations

import html
from typing import Any

from .stations import STATION_BY_ID, station_for_source, station_label

VIDEO_MODE_TITLE = {
    "black": "чёрный кадр",
    "image": "статичная картинка",
    "none": "только звук",
}


def fmt_duration(seconds: int) -> str:
    seconds = int(seconds)
    d, seconds = divmod(seconds, 86400)
    h, seconds = divmod(seconds, 3600)
    m, s = divmod(seconds, 60)
    if d:
        return f"{d}д {h}ч {m}м"
    if h:
        return f"{h}ч {m}м"
    if m:
        return f"{m}м {s}с"
    return f"{s}с"


def format_status(st: dict[str, Any]) -> str:
    src_url = str(st.get("source", "?"))
    station = station_for_source(src_url)
    cover_id = st.get("cover_station") or (station.id if station else "")
    video_line = VIDEO_MODE_TITLE.get(st.get("video_mode"), "?")
    if st.get("video_mode") == "image" and cover_id:
        cover_st = STATION_BY_ID.get(str(cover_id))
        if cover_st:
            video_line += f" ({html.escape(cover_st.title)})"

    lines = [
        "<b>🎚 Радио-стример</b>",
    ]
    if station:
        lines.append(
            f"Станция: <b>{html.escape(station.title)}</b> <code>{html.escape(station.id)}</code>"
        )
    lines.append(f"Источник: <code>{html.escape(src_url)}</code>")
    lines.extend(
        [
            f"Видео: {video_line}",
            f"Воркер работает: {fmt_duration(st.get('worker_uptime', 0))}",
        ]
    )
    if station:
        lines.append(
            "Название эфира в Telegram (вручную при старте RTMP): "
            f"<b>{html.escape(station_label(station))}</b>"
        )
    lines.append("")
    targets: list[dict[str, Any]] = st.get("targets", [])
    if not targets:
        lines.append("Целей нет. Добавьте: <code>/add имя rtmps://…</code>")
    for t in targets:
        name = html.escape(str(t.get("name", "?")))
        if t["running"]:
            lines.append(f"▶️ <b>{name}</b> — эфир, {fmt_duration(t['uptime'])}, рестартов: {t['restarts']}")
        elif t["enabled"]:
            lines.append(f"⏸ <b>{name}</b> — включена, но не идёт")
        else:
            lines.append(f"⏹️ <b>{name}</b> — выключена")
        lines.append(f"    <code>{html.escape(str(t.get('url_masked', '')))}</code>")
        if t.get("last_error"):
            lines.append(f"    ⚠️ {html.escape(str(t['last_error'])[:120])}")
    return "\n".join(lines)