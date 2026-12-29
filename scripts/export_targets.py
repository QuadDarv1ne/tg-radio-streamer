#!/usr/bin/env python3
"""Печатает цели из targets.json с замаскированными ключами (без секретов в лог).

Пример:
  python scripts/export_targets.py
  python scripts/export_targets.py --data-dir /app/data
"""

from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from streamer.targets import TargetStore
from streamer.worker import mask_url


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument(
        "--data-dir",
        default=os.getenv("DATA_DIR", "data"),
        help="Каталог с targets.json (по умолчанию DATA_DIR или data)",
    )
    args = parser.parse_args()
    path = os.path.join(args.data_dir, "targets.json")
    store = TargetStore(path)
    out = [
        {
            "name": t.name,
            "enabled": t.enabled,
            "url_masked": mask_url(t.url),
        }
        for t in store.all()
    ]
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
