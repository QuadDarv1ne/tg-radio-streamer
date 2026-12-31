"""Инлайн-клавиатуры в формате Telegram Bot API (dict). Stdlib-only."""

from __future__ import annotations

from typing import Any

from .catalog_health import effective_catalog_stations_from_health
from .station_select import short_station_title
from .stations import effective_catalog_stations, station_for_source

STATIONS_PER_PAGE = 6
# Колбэки настроек цели: ts:<имя> — экран, tp:<имя>:<id> — пресет, tr:<имя>:<id> — станция,
# trp:<имя> — вернуть общий источник, tsrc:<имя>:<стр> — страница выбора станции цели.
# Раздельные эфиры: pl / pl:<платформа> — экраны, pls:<платформа>:<стр> — страницы,
# pr:<платформа>:<id> — станция платформе, prp:<платформа> — общий источник.
TARGETS_PER_PAGE = 6


def _btn(text: str, callback_data: str) -> dict[str, str]:
    return {"text": text, "callback_data": callback_data}


def main_keyboard() -> dict[str, Any]:
    return {
        "inline_keyboard": [
            [_btn("▶️ Запустить всё", "st:all"), _btn("⏹️ Остановить всё", "sp:all")],
            [_btn("📊 Статус", "stat"), _btn("📡 Цели", "tg")],
            [_btn("📈 Сводка", "sum"), _btn("⚙️ Настройки", "tst")],
            [_btn("📻 Радиостанции", "rad"), _btn("🎵 Плейлисты", "p:l")],
            [_btn("🔀 Раздельные эфиры", "pl"), _btn("🗂 События", "ev")],
            [_btn("🎚 Качество звука", "cfg:"), _btn("🔄 С диска", "rld")],
            [_btn("🔑 Доступ", "acc")],
        ]
    }


def stations_keyboard(
    *,
    page: int = 0,
    current_source: str = "",
    health: dict[str, dict[str, Any]] | None = None,
    favorites: set[str] | None = None,
) -> dict[str, Any]:
    """Список станций с пагинацией; r:s:<id> — выбор, r:p:<n> — страница,
    r:f:<id> — звезда избранного, r:fv — показать только избранное."""
    stations = effective_catalog_stations_from_health(health) if health is not None else effective_catalog_stations()
    favs = favorites or set()
    if favs:
        # избранное вверху (в порядке каталога), остальное ниже — как в TUI
        order = {st.id: i for i, st in enumerate(stations)}
        stations = tuple(sorted(stations, key=lambda st: (0 if st.id in favs else 1, order.get(st.id, 9999))))
    total = len(stations)
    pages = max(1, (total + STATIONS_PER_PAGE - 1) // STATIONS_PER_PAGE)
    page = max(0, min(page, pages - 1))
    start = page * STATIONS_PER_PAGE
    chunk = stations[start : start + STATIONS_PER_PAGE]
    current = station_for_source(current_source or "")
    cur_id = current.id if current else ""

    rows: list[list[dict[str, str]]] = []
    for st in chunk:
        mark = "✓ " if st.id == cur_id else ""
        star = "★" if st.id in favs else "☆"
        # строка на станцию: имя (выбор эфира) + звезда (избранное)
        rows.append([_btn(f"{mark}{short_station_title(st.id)}", f"r:s:{st.id}"), _btn(star, f"r:f:{st.id}")])

    nav: list[dict[str, str]] = []
    if page > 0:
        nav.append(_btn("◀️", f"r:p:{page - 1}"))
    nav.append(_btn(f"· {page + 1}/{pages} ·", f"r:p:{page}"))
    if page < pages - 1:
        nav.append(_btn("▶️", f"r:p:{page + 1}"))
    nav.append(_btn("★ Избранные", "r:fv"))
    rows.append(nav)
    rows.append([_btn("🏠 Меню", "stat")])
    return {"inline_keyboard": rows}


def playlists_keyboard(
    playlists: list[dict[str, Any]],
    current_source: str = "",
) -> dict[str, Any]:
    """Список музыкальных плейлистов; p:s:<id> — включить в эфир.

    Колбэки p:l / p:s:<id> — отдельный неймспейс (у платформ уже заняты pl:/pls:).
    """
    rows: list[list[dict[str, str]]] = []
    for pl in playlists:
        pid = str(pl.get("id", ""))
        title = str(pl.get("title") or pid)
        count = len(pl.get("tracks", []))
        mark = "✓ " if current_source == f"playlist:{pid}" else ""
        rows.append([_btn(f"{mark}🎵 {title} · {count}", f"p:s:{pid}")])
    if not rows:
        rows.append([_btn("(плейлистов нет)", "p:l")])
    rows.append([_btn("🏠 Меню", "stat")])
    return {"inline_keyboard": rows}


def audio_settings_keyboard(settings: dict[str, Any]) -> dict[str, Any]:
    """Экран «Качество эфира»: громкость (loudnorm) и AAC-битрейт.

    Колбэки: cfg:ln — переключить нормализацию громкости, cfg:b:<id> — битрейт.
    """
    ln = bool(settings.get("audio_loudnorm", True))
    current_br = str(settings.get("audio_aac_bitrate", "192k"))

    rows: list[list[dict[str, str]]] = [
        [_btn(("🔊 Нормализация громкости: вкл" if ln else "🔇 Нормализация громкости: выкл"), "cfg:ln")],
    ]
    for br_id, label in (
        ("128", "128k — экономно"),
        ("192", "192k — стандарт"),
        ("256", "256k — высокое"),
        ("320", "320k — максимум"),
    ):
        mark = "✓ " if current_br == f"{br_id}k" else ""
        rows.append([_btn(f"{mark}{label}", f"cfg:b:{br_id}")])
    rows.append([_btn("🔄 Применить к эфирам", "cfg:apply"), _btn("🏠 Меню", "stat")])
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
    rows.append([_btn("⚙️ Настройки цели", "tst"), _btn("📊 Статус", "stat")])
    return {"inline_keyboard": rows}


# ---------- настройки целей (пресеты качества и свой источник) ----------


def _preset_label(p: Any, active: bool) -> str:
    mark = "✓ " if active else ""
    return f"{p.emoji} {mark}{p.title}"


def target_settings_keyboard(targets: list[dict[str, Any]]) -> dict[str, Any]:
    """Список целей → экран настройки конкретной цели (ts:<имя>)."""
    from streamer.presets import get_preset

    rows: list[list[dict[str, str]]] = []
    row: list[dict[str, str]] = []
    for t in targets:
        preset = get_preset(str(t.get("preset", "")))
        extra = f" ({preset.emoji}{preset.title})" if t.get("preset") else ""
        row.append(_btn(f"📡 {t['name']}{extra}", f"ts:{t['name']}"))
        if len(row) >= 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([_btn("🏠 Меню", "stat")])
    return {"inline_keyboard": rows}


def target_preset_keyboard(name: str, preset_id: str) -> dict[str, Any]:
    """Выбор пресета качества для цели: tp:<имя>:<preset>."""
    from streamer.presets import PRESET_ORDER, VIDEO_PRESETS

    rows: list[list[dict[str, str]]] = []
    for pid in PRESET_ORDER:
        p = VIDEO_PRESETS[pid]
        rows.append([_btn(_preset_label(p, pid == (preset_id or "")), f"tp:{name}:{pid}")])
    rows.append([_btn("⬅️ К цели", f"ts:{name}"), _btn("🏠 Меню", "stat")])
    return {"inline_keyboard": rows}


def target_source_keyboard(
    name: str,
    *,
    page: int = 0,
    current_source: str = "",
    target_source: str = "",
    health: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Станция для отдельного источника цели: tr:<имя>:<id>, trp — вернуть общий."""
    stations = effective_catalog_stations_from_health(health) if health is not None else effective_catalog_stations()
    total = len(stations)
    pages = max(1, (total + STATIONS_PER_PAGE - 1) // STATIONS_PER_PAGE)
    page = max(0, min(page, pages - 1))
    start = page * STATIONS_PER_PAGE
    chunk = stations[start : start + STATIONS_PER_PAGE]
    current = station_for_source(target_source or "")
    cur_id = current.id if current else ""

    rows: list[list[dict[str, str]]] = []
    for st in chunk:
        mark = "✓ " if st.id == cur_id else ""
        rows.append([_btn(f"{mark}{short_station_title(st.id)}", f"tr:{name}:{st.id}")])

    nav: list[dict[str, str]] = []
    if page > 0:
        nav.append(_btn("◀️", f"tsrc:{name}:{page - 1}"))
    nav.append(_btn(f"· {page + 1}/{pages} ·", f"tsrc:{name}:{page}"))
    if page < pages - 1:
        nav.append(_btn("▶️", f"tsrc:{name}:{page + 1}"))
    rows.append(nav)
    if target_source:
        rows.append([_btn("↩️ Общий источник воркера", f"trp:{name}")])
    rows.append([_btn("⬅️ К цели", f"ts:{name}"), _btn("🏠 Меню", "stat")])
    return {"inline_keyboard": rows}


# ---------- раздельные эфиры по платформам (Telegram / VK Play и др.) ----------

# Колбэки: pl — экран платформ, pl:<id> — список станций платформы (страница 0),
# pls:<id>:<стр> — страницы, pr:<id>:<station> — применить платформе, prp:<id> — общий источник.


def split_streams_keyboard(targets: list[dict[str, Any]], common_source: str = "") -> dict[str, Any]:
    """Экран «Раздельные эфиры»: по строке на платформу с текущей станцией."""
    from .platforms import PLATFORM_ORDER, platform_emoji, platform_title, target_platform

    rows: list[list[dict[str, str]]] = []
    for platform in PLATFORM_ORDER:
        group = [t for t in targets if target_platform(str(t.get("url_masked", ""))) == platform]
        if not group:
            continue
        # индивидуальные источники целей группы могут различаться — показываем первый не-общий
        sources = [str(t.get("source", "")) for t in group]
        own = next((s for s in sources if s), "")
        current = station_for_source(own or common_source)
        label = current.title if current else (own[:30] if own else "общий эфир")
        emoji = platform_emoji(platform)
        names = ", ".join(str(t.get("name", "?")) for t in group)
        rows.append(
            [
                _btn(
                    f"{emoji} {platform_title(platform)} · {label}"[:60],
                    f"pl:{platform}",
                )
            ]
        )
        rows.append([_btn(f"   └ {names}"[:60], f"pl:{platform}")])
    rows.append([_btn("⬅️ Настройки цели", "tst"), _btn("🏠 Меню", "stat")])
    return {"inline_keyboard": rows}


def platform_source_keyboard(
    platform: str,
    *,
    page: int = 0,
    common_source: str = "",
    target_source: str = "",
    health: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Станции для платформы: pr:<platform>:<id> — применить, prp:<platform> — общий."""
    stations = effective_catalog_stations_from_health(health) if health is not None else effective_catalog_stations()
    total = len(stations)
    pages = max(1, (total + STATIONS_PER_PAGE - 1) // STATIONS_PER_PAGE)
    page = max(0, min(page, pages - 1))
    start = page * STATIONS_PER_PAGE
    chunk = stations[start : start + STATIONS_PER_PAGE]
    current = station_for_source(target_source or "")
    cur_id = current.id if current else ""

    rows: list[list[dict[str, str]]] = []
    for st in chunk:
        mark = "✓ " if st.id == cur_id else ""
        rows.append([_btn(f"{mark}{short_station_title(st.id)}", f"pr:{platform}:{st.id}")])

    nav: list[dict[str, str]] = []
    if page > 0:
        nav.append(_btn("◀️", f"pls:{platform}:{page - 1}"))
    nav.append(_btn(f"· {page + 1}/{pages} ·", f"pls:{platform}:{page}"))
    if page < pages - 1:
        nav.append(_btn("▶️", f"pls:{platform}:{page + 1}"))
    rows.append(nav)
    if target_source:
        rows.append([_btn("↩️ Общий источник воркера", f"prp:{platform}")])
    rows.append([_btn("⬅️ Платформы", "pl"), _btn("🏠 Меню", "stat")])
    return {"inline_keyboard": rows}
