#!/usr/bin/env python3
"""Резервная копия data/targets.json и data/source.txt (без логов ffmpeg).

Пример:
  python scripts/backup_data.py
  python scripts/backup_data.py --data-dir /app/data --keep 10
"""

from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from streamer.data_backup import backup_data_dir


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data-dir", default=os.getenv("DATA_DIR", "data"), help="Каталог data воркера")
    parser.add_argument(
        "--keep",
        type=int,
        default=20,
        help="Сколько последних бэкапов оставить в data/backups/ (0 = не удалять старые)",
    )
    args = parser.parse_args()
    dest = backup_data_dir(args.data_dir, keep=args.keep, reason="manual")
    if dest is None:
        print("Нечего копировать (нет targets.json / source.txt)", file=sys.stderr)
        return 1
    print(dest)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
