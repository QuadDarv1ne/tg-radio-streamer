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
    # get_preset уже импортирован на уровне модуля из streamer.presets:
    # в bot.presets его нет — локальный импорт давал ImportError
    # при применении пресета (sync-путь callback_commands).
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


# ---------- раздельные эфиры по платформам ----------


def _platform_targets_line(platform: str, targets: list[dict[str, Any]], common_source: str) -> str:
    """Строки целей платформы: имя — что играет (свой источник или общий)."""
    from .platforms import target_platform

    lines = []
    for t in targets:
        if target_platform(str(t.get("url_masked", ""))) != platform:
            continue
        src = str(t.get("source", ""))
        if src:
            st = station_for_source(src)
            what = st.title if st else src[:40]
        else:
            st = station_for_source(common_source)
            what = f"{st.title} (общий)" if st else f"{common_source[:40]} (общий)"
        state = "▶️" if t.get("running") else "⏸"
        lines.append(f"{state} <b>{e2(str(t.get('name', '?')))}</b> — {e2(str(what))}")
    return "\n".join(lines)


def format_split_streams(targets: list[dict[str, Any]], common_source: str) -> str:
    """Экран «Раздельные эфиры»: платформы и что на них играет."""
    from .platforms import PLATFORM_TG

    tg_line = _platform_targets_line(PLATFORM_TG, targets, common_source)
    other_line = _platform_targets_line("other", targets, common_source)
    return (
        "🔀 <b>Раздельные эфиры</b>\n\n"
        f"{tg_line}\n\n"
        f"{other_line}\n\n"
        "Выберите платформу — зададите свою станцию для всех её каналов. "
        "Без своей станции платформа следует общему эфиру 📻."
    )


def format_platform_settings(platform: str, targets: list[dict[str, Any]], common_source: str) -> str:
    """Экран платформы: текущий источник всех её целей."""
    from .platforms import platform_emoji, platform_title, target_platform

    group = [t for t in targets if target_platform(str(t.get("url_masked", ""))) == platform]
    own = next((str(t.get("source", "")) for t in group if t.get("source")), "")
    if own:
        st = station_for_source(own)
        cur = f"📻 Своя станция: <b>{e2(st.title if st else own[:40])}</b>"
    else:
        st = station_for_source(common_source)
        cur = f"📻 Общий эфир: <b>{e2(st.title if st else common_source[:40])}</b>"
    return (
        f"{platform_emoji(platform)} <b>{e2(platform_title(platform))}</b>\n\n"
        f"{_platform_targets_line(platform, targets, common_source)}\n\n"
        f"{cur}\n\n"
        "Выберите станцию — все каналы платформы переключатся на неё."
    )


def format_platform_source_applied(platform: str, station_id: str, status: dict[str, Any]) -> str:
    from .platforms import platform_title

    st = STATION_BY_ID.get(station_id)
    title = platform_title(platform)
    name = f"<b>{e2(title)}</b>" if station_id else f"Платформа <b>{e2(title)}</b>"
    if st is None:
        return f"✅ {name}: общий эфир воркера.\n\n" + _status_short(status)
    tail = _status_short(status)
    return f"✅ {name}: станция <b>{e2(short_station_title(station_id))}</b> — {e2(st.title)}\n\n" + tail
