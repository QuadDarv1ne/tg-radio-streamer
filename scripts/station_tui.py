#!/usr/bin/env python3
"""TUI: каталог станций, избранное и переключение источника воркера.

  N / P  — следующая / предыдущая станция в порядке каталога (1…26)
  F      — избранное (избранные показываются вверху списка)
  Enter  — применить текущую станцию к воркеру (PUT /source)
  Q      — выход

Пример:
  python scripts/station_tui.py
  python scripts/station_tui.py --base http://127.0.0.1:8080
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from bot.config import BotConfig  # noqa: E402
from bot.stations import STATIONS, catalog_index, display_order  # noqa: E402

FAV_PATH = os.path.join("data", "station_favorites.json")


def _read_key() -> str:
    if sys.platform == "win32":
        import msvcrt

        ch = msvcrt.getwch()
        if ch in ("\x00", "\xe0"):
            msvcrt.getwch()
            return ""
        return ch
    import termios
    import tty

    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    try:
        tty.setraw(fd)
        ch = sys.stdin.read(1)
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)
    return ch


def load_favorites() -> set[str]:
    try:
        with open(FAV_PATH, encoding="utf-8") as fh:
            data = json.load(fh)
        return {str(x) for x in data if str(x) in {s.id for s in STATIONS}}
    except (OSError, json.JSONDecodeError, TypeError):
        return set()


def save_favorites(ids: set[str]) -> None:
    os.makedirs(os.path.dirname(FAV_PATH) or ".", exist_ok=True)
    ordered = [s.id for s in STATIONS if s.id in ids]
    with open(FAV_PATH, "w", encoding="utf-8") as fh:
        json.dump(ordered, fh, ensure_ascii=False, indent=2)


def apply_source(base: str, token: str, url: str) -> None:
    body = json.dumps({"url": url}).encode("utf-8")
    req = urllib.request.Request(
        f"{base.rstrip('/')}/source",
        data=body,
        method="PUT",
        headers={"Content-Type": "application/json", "X-Control-Token": token},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        json.loads(resp.read().decode("utf-8"))


def draw(current_idx: int, favorites: set[str]) -> None:
    cur = STATIONS[current_idx]
    lines = [
        "",
        "Станции (N/P — по каталогу; F — избранное; Enter — применить; Q — выход)",
        f"Текущая: [{current_idx + 1}/{len(STATIONS)}] {cur.title} ({cur.genre})  id={cur.id}",
        "",
    ]
    for st in display_order(favorites):
        n = catalog_index(st.id) + 1
        mark = ">"
        if st.id != cur.id:
            mark = " "
        fav = "★" if st.id in favorites else " "
        lines.append(f"{mark} {n:2} {fav} {st.id:<18} {st.title}")
    sys.stdout.write("\033[2J\033[H" if sys.stdout.isatty() else "")
    sys.stdout.write("\n".join(lines) + "\n")
    sys.stdout.flush()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base", default=os.getenv("CONTROL_URL", "http://127.0.0.1:8080"))
    parser.add_argument("--token", default="")
    args = parser.parse_args()
    token = args.token or BotConfig().control_token

    favorites = load_favorites()
    idx = 0
    draw(idx, favorites)
    while True:
        key = _read_key().lower()
        if not key:
            continue
        if key == "q":
            break
        if key == "n":
            idx = (idx + 1) % len(STATIONS)
        elif key == "p":
            idx = (idx - 1) % len(STATIONS)
        elif key == "f":
            sid = STATIONS[idx].id
            if sid in favorites:
                favorites.remove(sid)
            else:
                favorites.add(sid)
            save_favorites(favorites)
        elif key in ("\r", "\n"):
            st = STATIONS[idx]
            try:
                if not token:
                    raise RuntimeError("CONTROL_TOKEN не задан")
                apply_source(args.base, token, st.url)
                msg = f"OK: {st.id}"
            except (urllib.error.URLError, urllib.error.HTTPError, RuntimeError) as exc:
                msg = f"Ошибка: {exc}"
            sys.stdout.write(msg + "\n")
            sys.stdout.flush()
        draw(idx, favorites)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
