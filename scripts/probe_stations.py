#!/usr/bin/env python3
"""Smoke-test потоков каталога станций (для Task Scheduler / cron раз в сутки).

Пример (из корня репо):
  python scripts/probe_stations.py
  python scripts/probe_stations.py --json

Обновляет data/station_health.json: упавшие станции скрываются из кнопок бота
до следующей успешной проверки.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass

from bot.station_health import run_station_probe


def main() -> int:
    parser = argparse.ArgumentParser(description="Проверка радио-потоков каталога")
    parser.add_argument("--json", action="store_true", help="Вывод в JSON")
    parser.add_argument("--data-dir", default=os.getenv("DATA_DIR", "data"))
    parser.add_argument("--timeout", type=float, default=12.0)
    args = parser.parse_args()

    rows, failures = run_station_probe(data_dir=args.data_dir, timeout=args.timeout)
    if args.json:
        print(json.dumps({"ok": failures == 0, "failures": failures, "stations": rows}, ensure_ascii=False, indent=2))
    else:
        for r in rows:
            mark = "OK" if r["ok"] else "FAIL"
            print(f"[{mark}] {r['id']}: {r['detail']}")
        print(f"\nИтого: {len(rows) - failures}/{len(rows)} доступны.")
        print(f"Записано: {os.path.join(args.data_dir, 'station_health.json')}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
