"""Генерация public/stations.js из каталога bot/stations.py (без URL потоков).

Запуск: .venv/Scripts/python.exe scripts/build_site_stations.py
Пишет public/stations.js с массивом window.RADIO_STATIONS:
[{id, title, genre, nativeAac}] — публичная страница, ссылки на потоки не раскрываем.
id нужен сайту для переключения станции (POST /api/station принимает station_id).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_ROOT))

from bot.stations import catalog_stations  # noqa: E402

OUT = _ROOT / "public" / "stations.js"
HEADER = """\
// АВТОГЕНЕРАЦИЯ из bot/stations.py — скрипт scripts/build_site_stations.py.
// Не правьте вручную: изменения будут потеряны. URL потоков не публикуются.
"""


def main() -> None:
    rows = [
        {"id": st.id, "title": st.title, "genre": st.genre, "nativeAac": bool(st.native_aac)}
        for st in catalog_stations()
    ]
    body = HEADER + "window.RADIO_STATIONS = " + json.dumps(rows, ensure_ascii=False, indent=2) + ";\n"
    OUT.write_text(body, encoding="utf-8")
    print(f"OK: {OUT} — {len(rows)} станций")


if __name__ == "__main__":
    main()
