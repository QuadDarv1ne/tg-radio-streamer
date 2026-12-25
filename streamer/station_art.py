"""Обложки станций на видеодорожке стрима (data/art/<id>.jpg)."""
from __future__ import annotations

import os

from bot.stations import station_for_source


def _preferred_station_id(data_dir: str, source_url: str) -> str:
    meta = os.path.join(data_dir, "source_station.txt")
    try:
        with open(meta, encoding="utf-8") as fh:
            sid = fh.read().strip()
        if sid and art_file_path(data_dir, sid, absolute=False):
            return sid
    except OSError:
        pass
    st = station_for_source(source_url)
    return st.id if st else ""


def art_file_path(data_dir: str, station_id: str, *, absolute: bool = True) -> str:
    base = os.path.join(data_dir, "art", station_id)
    for ext in (".jpg", ".jpeg", ".png", ".webp"):
        path = base + ext
        if os.path.isfile(path):
            return os.path.abspath(path) if absolute else path
    return ""


def resolve_video_cover(
    source_url: str,
    data_dir: str,
    *,
    cfg_video_mode: str,
    cfg_video_image: str,
) -> tuple[str, str, str | None]:
    """(video_mode, video_image, station_id|None) — при наличии art переключаемся на image."""
    sid = _preferred_station_id(data_dir, source_url)
    if sid:
        art = art_file_path(data_dir, sid)
        if art:
            return "image", art, sid
    st = station_for_source(source_url)
    if st:
        art = art_file_path(data_dir, st.id)
        if art:
            return "image", art, st.id
    if cfg_video_mode == "image" and cfg_video_image:
        return "image", cfg_video_image, st.id if st else None
    return cfg_video_mode, cfg_video_image, st.id if st else None