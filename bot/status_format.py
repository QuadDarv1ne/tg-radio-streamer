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


def fmt_bytes(value: int | float | None) -> str:
    """Человекочитаемый размер: 512 МБ, 1.5 ГБ."""
    if value is None:
        return "?"
    size = float(value)
    if size < 1024:
        return f"{int(size)} Б"
    for unit in ("КБ", "МБ", "ГБ", "ТБ"):
        size /= 1024
        if size < 1024 or unit == "ТБ":
            return f"{size:.1f} {unit}"
    return f"{size:.1f} ТБ"


def format_resources(res: dict[str, Any] | None) -> list[str]:
    """Строки ресурсов хоста (CPU/RAM/диск/GPU) для Telegram; [] — данных нет."""
    if not res:
        return []
    lines: list[str] = []
    cpu = res.get("cpu") or {}
    mem = res.get("memory") or {}
    disk = res.get("disk") or {}
    parts: list[str] = []
    if cpu.get("percent") is not None:
        cores = cpu.get("count")
        parts.append(f"CPU {cpu['percent']}%" + (f" ({cores} ядер)" if cores else ""))
    if mem.get("percent") is not None:
        parts.append(f"RAM {mem['percent']}% ({fmt_bytes(mem.get('used'))}/{fmt_bytes(mem.get('total'))})")
    if disk.get("percent") is not None:
        parts.append(f"Диск {disk['percent']}% (свободно {fmt_bytes(disk.get('free'))})")
    if parts:
        lines.append(" · ".join(parts))
    for gpu in res.get("gpu") or []:
        name = html.escape(str(gpu.get("name", "GPU")))
        detail: list[str] = []
        if gpu.get("util") is not None:
            detail.append(f"{gpu['util']}%")
        if gpu.get("mem_used_mb") is not None and gpu.get("mem_total_mb") is not None:
            detail.append(f"{gpu['mem_used_mb']}/{gpu['mem_total_mb']} МБ")
        suffix = f" — {', '.join(detail)}" if detail else ""
        lines.append(f"🎮 {name}{suffix}")
    return lines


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
    lines.extend(format_resources(st.get("resources")))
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