#!/usr/bin/env python3
"""Проверка окружения перед запуском: токен бота, воркер, ffmpeg, data/.

Пример:
  python scripts/doctor.py
  python scripts/doctor.py --json
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass

from bot.config import split_ids  # noqa: E402
from bot.stations import STATIONS  # noqa: E402
from bot.worker_monitor import fetch_worker_json, probe_worker  # noqa: E402
from streamer.ffmpeg import detect_encoders  # noqa: E402
from streamer.proc_util import popen_flags  # noqa: E402
from streamer.station_art import art_file_path  # noqa: E402
from streamer.version import __version__  # noqa: E402


def _tg_get_me(token: str) -> tuple[bool, str]:
    url = f"https://api.telegram.org/bot{token}/getMe"
    try:
        with urllib.request.urlopen(url, timeout=15) as resp:
            data = json.loads(resp.read().decode())
        if data.get("ok"):
            user = data.get("result") or {}
            return True, f"@{user.get('username', '?')} (id {user.get('id')})"
        return False, str(data)
    except urllib.error.URLError as exc:
        return False, str(exc.reason)


def _local_port_open(port: int, *, host: str = "127.0.0.1", timeout: float = 0.8) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _check_local_status(token: str) -> tuple[bool, str]:
    if not _local_port_open(8080):
        return True, "воркер не слушает :8080"
    if not token:
        return False, "CONTROL_TOKEN не задан — /status вернёт 401"
    try:
        data = fetch_worker_json("http://127.0.0.1:8080", "/status", token, timeout=8.0)
    except RuntimeError as exc:
        return False, str(exc)[:200]
    targets = data.get("targets") if isinstance(data, dict) else None
    n = len(targets) if isinstance(targets, list) else 0
    running = sum(1 for t in targets if isinstance(t, dict) and t.get("running")) if isinstance(targets, list) else 0
    return True, f"ok, целей {n}, в эфире {running}"


def _check_ffmpeg(bin_name: str) -> tuple[bool, str]:
    path = shutil.which(bin_name) or bin_name
    try:
        out = subprocess.run(
            [path, "-version"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
            **popen_flags(),
        )
        if out.returncode == 0:
            lines = (out.stdout or "").splitlines()
            return True, (lines[0][:120] if lines else "ffmpeg запущен")
        return False, (out.stderr or out.stdout or "ffmpeg не запустился")[:200]
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, str(exc)


def run_checks() -> tuple[list[dict], int]:
    rows: list[dict] = []
    failures = 0

    def add(name: str, ok: bool, detail: str) -> None:
        nonlocal failures
        if not ok:
            failures += 1
        rows.append({"check": name, "ok": ok, "detail": detail})

    add("version", True, __version__)

    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        add("TELEGRAM_BOT_TOKEN", False, "не задан")
    else:
        ok, detail = _tg_get_me(token)
        add("TELEGRAM_BOT_TOKEN", ok, detail)

    admins = split_ids(os.getenv("ADMIN_IDS", ""))
    if admins:
        add("ADMIN_IDS", True, f"{len(admins)} id")
    else:
        add("ADMIN_IDS", True, "пусто (бот открыт всем)")

    control_url = os.getenv("CONTROL_URL", "").strip()
    control_token = os.getenv("CONTROL_TOKEN", "").strip()
    if not control_token and _local_port_open(8080):
        add("CONTROL_TOKEN", False, "нужен для /status и control API на :8080")
    elif control_token:
        add("CONTROL_TOKEN", True, "задан")

    ok, detail = _check_local_status(control_token)
    add("worker /status (127.0.0.1:8080)", ok, detail)

    if control_url:
        result = probe_worker(control_url, control_token, timeout=8.0)
        add("CONTROL_URL", result.ok, result.message or "ok")
    else:
        add("CONTROL_URL", True, "не задан (норма для run_local / только воркер)")

    ffmpeg_bin = os.getenv("FFMPEG_BIN", "ffmpeg")
    if control_url and not os.getenv("FFMPEG_BIN"):
        add("ffmpeg", True, "пропуск (управление через remote API)")
    else:
        ok, detail = _check_ffmpeg(ffmpeg_bin)
        add("ffmpeg", ok, detail)

    data_dir = os.getenv("DATA_DIR", "data")
    if os.path.isdir(data_dir):
        writable = os.access(data_dir, os.W_OK)
        targets = os.path.join(data_dir, "targets.json")
        extra = ", targets.json есть" if os.path.isfile(targets) else ", targets.json нет"
        add("DATA_DIR", writable, f"{data_dir}{extra}")
    else:
        add("DATA_DIR", False, f"каталог {data_dir!r} не найден")

    webhook = os.getenv("WEBHOOK_SECRET", "")
    if control_url or webhook:
        add("WEBHOOK_SECRET", bool(webhook), "задан" if webhook else "пуст (нужен для Vercel/Netlify)")

    encoders = detect_encoders(ffmpeg_bin)
    hw = [enc for enc in ("h264_nvenc", "h264_qsv", "h264_amf") if enc in encoders]
    add(
        "video_encoder",
        True,
        f"GPU-энкодеры: {', '.join(hw) if hw else 'нет (только CPU libx264)'}"
        f" · VIDEO_ENCODER=auto выберет {'GPU' if hw else 'libx264'}",
    )

    art_dir = os.path.join(data_dir, "art")
    need = len(STATIONS)
    n_art = sum(1 for s in STATIONS if art_file_path(data_dir, s.id))
    add(
        "station_art",
        n_art >= need,
        f"{n_art}/{need} обложек по id станции в {art_dir} (make art / fetch_station_art.py)",
    )

    return rows, failures


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--json", action="store_true", help="Вывод в JSON")
    args = parser.parse_args()
    rows, failures = run_checks()
    if args.json:
        print(json.dumps({"checks": rows, "failures": failures}, ensure_ascii=False, indent=2))
    else:
        for row in rows:
            mark = "OK" if row["ok"] else "FAIL"
            print(f"[{mark}] {row['check']}: {row['detail']}")
        print(f"\nИтого: {len(rows) - failures}/{len(rows)} проверок пройдено.")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
