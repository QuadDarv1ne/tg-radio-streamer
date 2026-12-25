#!/usr/bin/env python3
"""localtunnel → .env CONTROL_URL → Vercel Production (и redeploy).

Держит туннель к воркеру на :8080; при новом URL обновляет Vercel автоматически.
Нужны: Node/npx, запущенный ``python -m streamer.worker``, ``vercel login``.

  python scripts/localtunnel_vercel_watch.py
  python scripts/localtunnel_vercel_watch.py --no-vercel   # только .env
  python scripts/localtunnel_vercel_watch.py --dry-run

Остановка: Ctrl+C.
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

try:
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
except ImportError:
    pass

from scripts.dotenv_util import update_dotenv_key  # noqa: E402

LT_URL_RE = re.compile(r"your url is:\s*(https://\S+)", re.IGNORECASE)
DEFAULT_LT = ("npx", "--yes", "localtunnel@2.0.2")


def worker_listening(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def _npx_cmd(port: int) -> list[str]:
    if os.name == "nt":
        npx = shutil.which("npx") or shutil.which("npx.cmd")
        if not npx:
            raise SystemExit("npx не найден — установите Node.js")
        return [npx, *DEFAULT_LT[1:], "--port", str(port)]
    return [*DEFAULT_LT, "--port", str(port)]


def start_localtunnel(port: int) -> subprocess.Popen[str]:
    return subprocess.Popen(
        _npx_cmd(port),
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )


def read_tunnel_url(proc: subprocess.Popen[str], *, wait_sec: float = 90.0) -> str:
    assert proc.stdout is not None
    deadline = time.monotonic() + wait_sec
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"localtunnel завершился (код {proc.returncode}) до выдачи URL")
        line = proc.stdout.readline()
        if not line:
            time.sleep(0.2)
            continue
        print(line, end="", flush=True)
        m = LT_URL_RE.search(line)
        if m:
            return m.group(1).rstrip("/")
    raise TimeoutError("не дождались строки «your url is:» от localtunnel")


def sync_dotenv(control_url: str) -> bool:
    env_path = ROOT / ".env"
    changed = update_dotenv_key(env_path, "CONTROL_URL", control_url)
    if changed:
        print(f"  .env CONTROL_URL = {control_url}")
    else:
        print(f"  .env CONTROL_URL уже {control_url}")
    return changed


def sync_vercel(control_url: str, *, dry_run: bool, deploy: bool) -> None:
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "push_vercel_env", ROOT / "scripts" / "push_vercel_env.py"
    )
    if spec is None or spec.loader is None:
        raise RuntimeError("не удалось загрузить push_vercel_env.py")
    pv = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pv)

    print("  Vercel Production CONTROL_URL…")
    pv.push_control_url(
        control_url,
        dry_run=dry_run,
        deploy=deploy,
        push_token=False,
    )


def run_session(port: int, *, use_vercel: bool, dry_run: bool, deploy: bool) -> None:
    print(f"Запуск localtunnel → 127.0.0.1:{port}")
    proc = start_localtunnel(port)
    try:
        url = read_tunnel_url(proc)
        print(f"\n→ Туннель: {url}\n")
        sync_dotenv(url)
        if use_vercel:
            sync_vercel(url, dry_run=dry_run, deploy=deploy)
        elif not dry_run:
            print("  (Vercel пропущен — задайте URL вручную или без --no-vercel)")
        print("\nТуннель активен. Ctrl+C — остановить.\n")
        while proc.poll() is None:
            time.sleep(1)
        code = proc.returncode
        print(f"localtunnel завершился (код {code})")
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()


def main() -> int:
    parser = argparse.ArgumentParser(description="localtunnel + авто-синхронизация CONTROL_URL с Vercel")
    parser.add_argument("--port", type=int, default=int(os.getenv("CONTROL_PORT", "8080")))
    parser.add_argument("--no-vercel", action="store_true", help="только обновить .env")
    parser.add_argument("--no-deploy", action="store_true", help="обновить env на Vercel без redeploy")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--restart-delay",
        type=float,
        default=5.0,
        help="пауза перед перезапуском туннеля после обрыва",
    )
    args = parser.parse_args()

    if not worker_listening(args.port):
        print(
            f"Воркер не слушает 127.0.0.1:{args.port}. "
            "Сначала: python -m streamer.worker",
            file=sys.stderr,
        )
        return 1

    while True:
        try:
            run_session(
                args.port,
                use_vercel=not args.no_vercel,
                dry_run=args.dry_run,
                deploy=not args.no_deploy,
            )
        except KeyboardInterrupt:
            print("\nОстановлено.")
            return 0
        except (RuntimeError, TimeoutError, SystemExit) as exc:
            print(f"Ошибка: {exc}", file=sys.stderr)
        if args.dry_run:
            return 1
        print(f"Перезапуск через {args.restart_delay:.0f} с…")
        time.sleep(args.restart_delay)


if __name__ == "__main__":
    raise SystemExit(main())