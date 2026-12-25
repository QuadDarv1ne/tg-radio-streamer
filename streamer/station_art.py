"""Обложки станций на видеодорожке стрима (data/art/<id>.jpg)."""
from __future__ import annotations

import os

from bot.stations import station_for_source


def art_file_path(data_dir: str, station_id: str) -> str:
    base = os.path.join(data_dir, "art", station_id)
    for ext in (".jpg", ".jpeg", ".png", ".webp"):
        path = base + ext
        if os.path.isfile(path):
            return path
    return ""


def resolve_video_cover(
    source_url: str,
    data_dir: str,
    *,
    cfg_video_mode: str,
    cfg_video_image: str,
) -> tuple[str, str, str | None]:
    """(video_mode, video_image, station_id|None) — при наличии art переключаемся на image."""
    st = station_for_source(source_url)
    if st:
        art = art_file_path(data_dir, st.id)
        if art:
            return "image", art, st.id
    if cfg_video_mode == "image" and cfg_video_image:
        return "image", cfg_video_image, st.id if st else None
    return cfg_video_mode, cfg_video_image, st.id if st else None