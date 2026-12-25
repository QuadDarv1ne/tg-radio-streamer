"""Форматирование статуса воркера для Telegram (HTML). Только stdlib."""
from __future__ import annotations

import html
from typing import Any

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
    lines = [
        "<b>🎚 Радио-стример</b>",
        f"Источник: <code>{html.escape(str(st.get('source', '?')))}</code>",
        f"Видео: {VIDEO_MODE_TITLE.get(st.get('video_mode'), '?')}",
        f"Воркер работает: {fmt_duration(st.get('worker_uptime', 0))}",
        "",
    ]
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