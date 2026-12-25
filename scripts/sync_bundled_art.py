#!/usr/bin/env python3
"""Скопировать assets/station_art/*.jpg → data/art/ (если файла нет или он <12KB)."""
from __future__ import annotations

import os
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from bot.stations import STATIONS  # noqa: E402

MIN_BYTES = 12_000


def main() -> int:
    src_dir = os.path.join(ROOT, "assets", "station_art")
    dst_dir = os.path.join(os.getenv("DATA_DIR", "data"), "art")
    if not os.path.isdir(src_dir):
        print("Нет каталога", src_dir)
        return 1
    os.makedirs(dst_dir, exist_ok=True)
    n = 0
    for st in STATIONS:
        src = os.path.join(src_dir, f"{st.id}.jpg")
        dst = os.path.join(dst_dir, f"{st.id}.jpg")
        if not os.path.isfile(src):
            continue
        if os.path.isfile(dst) and os.path.getsize(dst) >= MIN_BYTES:
            continue
        shutil.copy2(src, dst)
        print("[bundled]", st.id)
        n += 1
    print(f"Синхронизировано: {n} → {dst_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())