#!/usr/bin/env python3
"""Периодическая проверка воркера с уведомлением админов в Telegram при сбое.

Для cron/systemd timer (каждые 5 минут):
  python scripts/watch_worker.py

Переменные: CONTROL_URL, CONTROL_TOKEN, TELEGRAM_BOT_TOKEN, ADMIN_IDS
(подхватывается .env через bot.config / streamer.config).

Состояние cooldown хранится в data/watch_worker.json — повторный алерт
не чаще --cooldown секунд для одного и того же типа сбоя.
После восстановления можно получить сообщение «снова в норме» (--recover).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass

from bot.config import split_ids  # noqa: E402
from bot.tg_api_sync import notify_admins  # noqa: E402
from bot.worker_monitor import probe_worker  # noqa: E402


def _state_path(data_dir: str) -> Path:
    return Path(data_dir) / "watch_worker.json"


def _load_state(path: Path) -> dict:
    try:
        with path.open(encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _save_state(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as fh:
        json.dump(state, fh, ensure_ascii=False, indent=2)
    tmp.replace(path)


def _should_notify(state: dict, key: str, cooldown: float) -> bool:
    now = time.time()
    last = float(state.get(key, 0))
    return now - last >= cooldown


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--url", default=os.getenv("CONTROL_URL", "").strip(), help="URL воркера (CONTROL_URL)")
    parser.add_argument("--token", default=os.getenv("CONTROL_TOKEN", "").strip(), help="CONTROL_TOKEN")
    parser.add_argument("--bot-token", default=os.getenv("TELEGRAM_BOT_TOKEN", ""), help="TELEGRAM_BOT_TOKEN")
    parser.add_argument("--admin-ids", default=os.getenv("ADMIN_IDS", ""), help="ADMIN_IDS через запятую")
    parser.add_argument(
        "--data-dir",
        default=os.getenv("DATA_DIR", "data"),
        help="Каталог для watch_worker.json (cooldown)",
    )
    parser.add_argument("--cooldown", type=float, default=600.0, help="Минимум секунд между одинаковыми алертами")
    parser.add_argument(
        "--mode",
        choices=("expect-running", "strict-health", "health"),
        default="expect-running",
        help="Как проверять воркер (по умолчанию — включённые цели должны стримить)",
    )
    parser.add_argument(
        "--recover",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Сообщение в Telegram после восстановления (по умолчанию включено)",
    )
    args = parser.parse_args()

    if not args.url:
        print("CONTROL_URL / --url не задан", file=sys.stderr)
        return 2

    expect_running = args.mode == "expect-running"
    strict_health = args.mode == "strict-health"
    result = probe_worker(args.url, args.token, expect_running=expect_running, strict_health=strict_health)

    state_file = _state_path(args.data_dir)
    state = _load_state(state_file)
    alert_key = f"alert:{args.mode}"
    recover_key = f"recover:{args.mode}"
    admins = split_ids(args.admin_ids)
    bot_token = args.bot_token

    if result.ok:
        was_failing = state.get("last_ok") is False
        if (
            args.recover
            and was_failing
            and bot_token
            and admins
            and _should_notify(state, recover_key, args.cooldown)
        ):
            text = (
                f"🟢 <b>Мониторинг воркера</b>\n<code>{args.url}</code>\n\n"
                "Снова в норме"
                + (f" ({result.message})" if result.message not in ("ok", "") else ".")
            )
            notify_admins(bot_token, admins, text)
            state[recover_key] = time.time()
        state["last_ok"] = True
        state.pop(alert_key, None)
        _save_state(state_file, state)
        if result.message != "ok":
            print(result.message, file=sys.stderr)
        return 0

    if bot_token and admins and _should_notify(state, alert_key, args.cooldown):
        text = f"🚨 <b>Мониторинг воркера</b>\n<code>{args.url}</code>\n\n{result.message}"
        notify_admins(bot_token, admins, text)
        state[alert_key] = time.time()
        state["last_ok"] = False
        _save_state(state_file, state)
    else:
        print(result.message, file=sys.stderr)
        state["last_ok"] = False
        _save_state(state_file, state)

    return 1


if __name__ == "__main__":
    raise SystemExit(main())