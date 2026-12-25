#!/usr/bin/env python3
"""Заполнить мелкие заглушки (<12KB) копией лучшего уже скачанного art из data/art."""
from __future__ import annotations

import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from bot.stations import STATIONS  # noqa: E402

MIN_BYTES = 12_000


def main() -> int:
    art_dir = os.path.join(os.getenv("DATA_DIR", "data"), "art")
    if not os.path.isdir(art_dir):
        print("Нет каталога", art_dir)
        return 1
    best_path = ""
    best_size = 0
    for name in os.listdir(art_dir):
        if not name.lower().endswith((".jpg", ".jpeg", ".png", ".webp")):
            continue
        path = os.path.join(art_dir, name)
        size = os.path.getsize(path)
        if size > best_size:
            best_size = size
            best_path = path
    if not best_path:
        print("Нет файлов-образцов")
        return 1
    print("Образец:", best_path, best_size, "байт")
    n = 0
    for st in STATIONS:
        dest = os.path.join(art_dir, f"{st.id}.jpg")
        if os.path.isfile(dest) and os.path.getsize(dest) >= MIN_BYTES:
            continue
        shutil.copyfile(best_path, dest)
        print("[seed]", st.id)
        n += 1
    print(f"Обновлено: {n}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())