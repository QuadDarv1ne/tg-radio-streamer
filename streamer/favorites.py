"""Избранные радиостанции: JSON-файл в data_dir воркера (единый с TUI).

Формат совместим с scripts/station_tui.py: список id станций в порядке каталога,
например ["rp_main", "evropa_plus"]. Кроссплатформенность записи — как в
streamer.data_backup: tempfile на том же каталоге + os.replace.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile

from bot.stations import STATIONS

log = logging.getLogger(__name__)


def favorites_path(data_dir: str) -> str:
    return os.path.join(data_dir, "station_favorites.json")


def load_favorites(data_dir: str) -> list[str]:
    """Список избранного; мусор и неизвестные id отбрасываются."""
    try:
        with open(favorites_path(data_dir), encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, json.JSONDecodeError):
        return []
    if not isinstance(data, list):
        return []
    known = {s.id for s in STATIONS}
    seen: set[str] = set()
    out: list[str] = []
    for item in data:
        sid = str(item)
        if sid in known and sid not in seen:
            seen.add(sid)
            out.append(sid)
    # порядок — по каталогу (как save_favorites в TUI)
    order = {s.id: i for i, s in enumerate(STATIONS)}
    out.sort(key=lambda sid: order.get(sid, len(order)))
    return out


def save_favorites(data_dir: str, ids: list[str]) -> list[str]:
    """Сохранить список; возвращает нормализованный. Валидность id проверяет вызывающий."""
    known = {s.id for s in STATIONS}
    seen: set[str] = set()
    clean: list[str] = []
    for raw in ids:
        sid = str(raw)
        if sid in known and sid not in seen:
            seen.add(sid)
            clean.append(sid)
    order = {s.id: i for i, s in enumerate(STATIONS)}
    clean.sort(key=lambda sid: order.get(sid, len(order)))

    path = favorites_path(data_dir)
    directory = os.path.dirname(path)
    try:
        if directory:
            os.makedirs(directory, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=directory or ".", prefix=".fav-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(clean, fh, ensure_ascii=False, indent=2)
                fh.write("\n")
            os.replace(tmp, path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
    except OSError as exc:
        log.warning("Не удалось сохранить избранное в %s: %s", path, exc)
        raise ValueError("не удалось сохранить избранное на диске") from exc
    return clean


def toggle_favorite(data_dir: str, station_id: str) -> tuple[list[str], bool]:
    """Добавить/убрать станцию. Возвращает (список, добавлена ли сейчас)."""
    ids = load_favorites(data_dir)
    if station_id in ids:
        ids.remove(station_id)
        added = False
    else:
        ids.append(station_id)
        added = True
    return save_favorites(data_dir, ids), added
