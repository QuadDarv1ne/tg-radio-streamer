"""Форматирование экрана настроек цели (пресет качества + свой источник)."""

from __future__ import annotations

import html
from typing import Any

from streamer.presets import get_preset

from .station_select import short_station_title
from .stations import STATION_BY_ID, station_for_source
from .status_format import fmt_duration


def format_target_settings(t: dict[str, Any], common_source: str) -> str:
    """Текст экрана «Настройки цели»: текущий пресет и источник."""
    from html import escape as e

    name = e(str(t.get("name", "?")))
    preset = get_preset(str(t.get("preset", "")))
    if t.get("preset"):
        preset_line = (
            f"{preset.emoji} <b>{e(preset.title)}</b> — "
            f"{e(preset.video_size)} @ {e(preset.video_fps)} fps, {e(preset.video_bitrate)}"
        )
        if preset.note:
            preset_line += f"\n⚠️ {e(preset.note)}"
    else:
        preset_line = f"{preset.emoji} Глобальные настройки (.env)"

    src = str(t.get("source", ""))
    if src:
        st = station_for_source(src)
        if st:
            src_line = f"📻 <b>{e(st.title)}</b> (свой источник)"
        else:
            src_line = f"📻 Свой источник: <code>{e(src[:60])}</code>"
    else:
        st = station_for_source(common_source)
        common = st.title if st else common_source
        src_line = f"📻 Общий эфир: <b>{e(str(common))}</b> (как у всех целей)"

    running = bool(t.get("running"))
    state = "▶️ в эфире, " + fmt_duration(int(t.get("uptime", 0))) if running else "⏸ не идёт"
    return (
        f"⚙️ <b>Цель {name}</b> — {state}\n\n"
        f"Качество видео:\n{preset_line}\n\n"
        f"Источник:\n{src_line}\n\n"
        "Выберите настройку кнопкой ниже — эфир цели перезапустится."
    )


def format_preset_applied(name: str, preset_id: str, status: dict[str, Any]) -> str:
    from .presets import get_preset

    p = get_preset(preset_id)
    if p.video_size:
        params = f"{p.video_size} @ {p.video_fps} fps, {p.video_bitrate}"
    else:
        params = "настройки .env"
    return f"✅ Пресет <b>{e2(p.title)}</b> для <b>{e2(name)}</b>: {params}\n\n" + _status_short(status)


def format_target_source_applied(name: str, station_id: str, status: dict[str, Any]) -> str:
    st = STATION_BY_ID.get(station_id)
    if st is None:
        return f"✅ Источник цели <b>{e2(name)}</b> — общий эфир воркера.\n\n" + _status_short(status)
    return (
        f"✅ <b>{e2(name)}</b>: своя станция <b>{e2(short_station_title(station_id))}</b> — "
        f"{e2(st.title)}\n\n" + _status_short(status)
    )


def _status_short(status: dict[str, Any]) -> str:
    """Краткий хвост статуса: только цели (без шапки)."""
    from .status_format import format_status

    full = format_status(status)
    idx = full.find("\n\n")
    return full[idx + 2 :] if idx >= 0 else full


def e2(s: str) -> str:
    return html.escape(str(s))
