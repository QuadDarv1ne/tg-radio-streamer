"""Формат журнала событий воркера для Telegram (HTML)."""

from __future__ import annotations

import html
import time
from typing import Any

from .status_format import fmt_duration

# kind → (иконка, подпись); иконка стоит перед текстом события
EVENT_LABELS: dict[str, tuple[str, str]] = {
    "stream_down": ("🔴", "падение"),
    "stream_ok": ("🟢", "восстановлено"),
    "stream_spawn_fail": ("⚠️", "не запускается"),
    "stream_restart_forced": ("🔄", "принудительный рестарт"),
    "source_change": ("📻", "смена станции"),
    "key_rotate": ("🔁", "ротация ключа"),
    "target_add": ("➕", "цель добавлена"),
    "target_remove": ("🗑", "цель удалена"),
    "preset_change": ("🎚", "пресет"),
    "start_all": ("▶️", "запуск всего"),
    "stop_all": ("⏹️", "остановка всего"),
    "start_one": ("▶️", "запуск цели"),
    "stop_one": ("⏹️", "остановка цели"),
    "reload": ("🔄", "перечитано с диска"),
    "fallback": ("🛟", "авто-фолбэк источника"),
    "probe_result": ("🔍", "проверка каталога"),
}


def fmt_event_time(ts: Any) -> str:
    """Человекочитаемое время события по локальной машине читателя."""
    try:
        stamp = int(ts)
    except (TypeError, ValueError):
        return "?"
    return time.strftime("%d.%m %H:%M", time.localtime(stamp))


def ago_text(ts: Any, now: float | None = None) -> str:
    """«5 м назад» — быстро понять свежесть записи без чтения времени."""
    try:
        stamp = int(ts)
    except (TypeError, ValueError):
        return ""
    now = time.time() if now is None else now
    return f"{fmt_duration(max(0, int(now - stamp)))} назад"


def format_events(events: list[dict[str, Any]], *, limit: int = 20) -> str:
    """Список последних событий (новые сверху); [] — журнал пуст."""
    if not events:
        return (
            "<b>🗂 Журнал событий</b>\n\nСобытий пока нет: падений, ротаций ключей "
            "и смен станций не случалось с момента запуска воркера."
        )
    now = time.time()
    lines = ["<b>🗂 Журнал событий</b>"]
    for row in events[:limit]:
        kind = str(row.get("kind", ""))
        icon, label = EVENT_LABELS.get(kind, ("•", kind or "событие"))
        name = str(row.get("name", "") or "")
        detail = str(row.get("detail", "") or "")
        head = f"{icon} <b>{html.escape(name)}</b> — {label}" if name else f"{icon} {label}"
        if detail:
            head += f": {html.escape(detail[:150])}"
        when = fmt_event_time(row.get("ts"))
        ago = ago_text(row.get("ts"), now)
        stamp = f"{when} ({ago})" if ago else when
        lines.append(f"{head}\n    <i>{stamp}</i>")
    return "\n".join(lines)
