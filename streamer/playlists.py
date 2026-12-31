"""Музыкальные плейлисты как источник стрима (data/playlists/<id>/).

Плейлист — папка с mp3-файлами и playlist.json:
    {"id": "piano", "title": "Фортепиано", "tracks": ["01. ... .mp3", ...]}
Источник для ffmpeg собирается в concat-файл (filelist), крутится по кругу
(-stream_loop -1) — локальные файлы, сеть не нужна, радио-молчание невозможно.

Синтаксис playlist:<id>; плейлисты ищутся в <data_dir>/playlists/<id> и в
assets/playlists/<id> (встроенные в пакет).
"""

from __future__ import annotations

import json
import logging
import os
import re

log = logging.getLogger(__name__)

PLAYLIST_RE = re.compile(r"^playlist:([a-z0-9_-]{1,64})$")

# <data_dir>/playlists/<id> — пользовательские (заливаются на ВМ),
# assets/playlists/<id> — встроенные в пакет.
_USER_ROOT_NAME = "playlists"
_BUNDLED_ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "playlists")


def parse_playlist_source(url: str) -> str:
    """playlist:<id> → id; иначе "". Не раскрывает содержимое — только разбор."""
    m = PLAYLIST_RE.match((url or "").strip())
    return m.group(1) if m else ""


def playlist_roots(data_dir: str) -> list[str]:
    roots = [os.path.join(data_dir, _USER_ROOT_NAME)]
    if _BUNDLED_ROOT not in roots:
        roots.append(_BUNDLED_ROOT)
    return roots


def playlist_dir(data_dir: str, playlist_id: str) -> str:
    """Каталог плейлиста: сначала data/playlists/<id>, потом assets/playlists/<id>.

    Каталог без playlist.json не считается плейлистом — иначе пустой
    data/playlists/<id> (создаётся build_concat_file) затенял бы встроенный.
    """
    if not PLAYLIST_RE.fullmatch("playlist:" + playlist_id):
        return ""
    for root in playlist_roots(data_dir):
        path = os.path.join(root, playlist_id)
        if os.path.isfile(os.path.join(path, "playlist.json")):
            return path
    return ""


def load_playlist(data_dir: str, playlist_id: str) -> dict | None:
    """playlist.json плейлиста (id/title/tracks) или None."""
    path = os.path.join(playlist_dir(data_dir, playlist_id), "playlist.json")
    if not path or not os.path.isfile(path):
        return None
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        log.warning("Битый playlist.json в %s", path)
        return None
    if not isinstance(data, dict):
        return None
    title = str(data.get("title") or playlist_id)
    tracks = [str(t) for t in data.get("tracks", []) if str(t).strip()]
    return {"id": playlist_id, "title": title, "tracks": tracks}


def list_playlists(data_dir: str) -> list[dict]:
    """Все доступные плейлисты (пользовательские + встроенные), по id."""
    seen: dict[str, dict] = {}
    for root in playlist_roots(data_dir):
        if not os.path.isdir(root):
            continue
        try:
            entries = sorted(os.listdir(root))
        except OSError:
            continue
        for name in entries:
            if name in seen or not PLAYLIST_RE.fullmatch("playlist:" + name):
                continue
            pl = load_playlist(data_dir, name)
            if pl and pl["tracks"]:
                seen[name] = pl
    return [seen[k] for k in sorted(seen)]


def build_concat_file(playlist: dict, data_dir: str) -> str:
    """Временный concat-файл для ffmpeg (-f concat -safe 0 -i filelist).

    Пишется в data/playlists/<id>/.concat.m3u — переживает перезапуски воркера,
    пути абсолютные (ffmpeg читает файлы построчно). ВАЖНО: даже для встроенных
    плейлистов (assets/playlists — только чтение для сервиса) файл кладётся в
    data_dir, иначе PermissionError роняет watchdog-цикл.
    """
    pid = playlist["id"]
    directory = playlist_dir(data_dir, pid)
    if not directory:
        raise ValueError(f"Плейлист {pid} не найден")
    lines = []
    for track in playlist["tracks"]:
        full = os.path.abspath(os.path.join(directory, track))
        if not os.path.isfile(full):
            log.warning("Плейлист %s: трек не найден, пропускаю: %s", pid, track)
            continue
        # одинарные кавычки внутри пути экранируем удвоением (concat-формат)
        safe = full.replace("'", "'\\''")
        lines.append(f"file '{safe}'")
    if not lines:
        raise ValueError(f"В плейлисте {pid} нет доступных треков")
    out_dir = os.path.join(data_dir, _USER_ROOT_NAME, pid)
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, ".concat.m3u")
    tmp = out + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    os.replace(tmp, out)
    return out


def playlist_cover(data_dir: str, playlist_id: str) -> str:
    """Обложка плейлиста: cover.jpg|png|webp в папке плейлиста, иначе ""."""
    directory = playlist_dir(data_dir, playlist_id)
    if not directory:
        return ""
    for ext in (".jpg", ".jpeg", ".png", ".webp"):
        path = os.path.join(directory, f"cover{ext}")
        if os.path.isfile(path):
            return path
    return ""
