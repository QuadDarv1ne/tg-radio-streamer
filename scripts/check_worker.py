#!/usr/bin/env python3
"""Проверка control API воркера (health / status). Код выхода 0 — ок, 1 — сбой.

Примеры:
  python scripts/check_worker.py http://127.0.0.1:8080
  python scripts/check_worker.py https://my-radio.fly.dev --token "$CONTROL_TOKEN"
  python scripts/check_worker.py https://my-radio.fly.dev --token "$CONTROL_TOKEN" --expect-running
"""

from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from bot.worker_monitor import (  # noqa: E402
    evaluate_health,
    evaluate_status,
    fetch_worker_json,
    probe_worker,
)

# тесты импортируют evaluate_* из загруженного модуля check_worker
__all__ = ["evaluate_health", "evaluate_status", "fetch_worker_json", "main"]


def main() -> int:
    parser = argparse.ArgumentParser(description="Проверка health/status воркера tg-radio-streamer")
    parser.add_argument("base_url", help="Базовый URL воркера, например http://127.0.0.1:8080")
    parser.add_argument("--token", default="", help="X-Control-Token (если задан на воркере)")
    parser.add_argument("--status", action="store_true", help="Запросить /status (без --expect-running)")
    parser.add_argument(
        "--expect-running",
        action="store_true",
        help="С /status: код 1, если есть включённые цели без работающего ffmpeg",
    )
    parser.add_argument(
        "--strict-health",
        action="store_true",
        help="С /health: код 1, если targets_total>0, но running_streams=0",
    )
    args = parser.parse_args()

    if args.status and not args.expect_running:
        try:
            data = fetch_worker_json(args.base_url, "/status", args.token)
        except RuntimeError as exc:
            print(exc, file=sys.stderr)
            return 1
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0 if data.get("ok", True) else 1

    result = probe_worker(
        args.base_url,
        args.token,
        expect_running=args.expect_running,
        strict_health=args.strict_health,
    )
    if result.data:
        print(json.dumps(result.data, ensure_ascii=False, indent=2))
    if not result.ok:
        print(result.message, file=sys.stderr)
        return 1
    if result.message != "ok":
        print(result.message, file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
