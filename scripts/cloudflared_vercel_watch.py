#!/usr/bin/env python3
"""cloudflared → .env CONTROL_URL → Vercel (альтернатива localtunnel).

Режимы:
  • Quick Tunnel (по умолчанию): cloudflared tunnel --url http://127.0.0.1:PORT
    URL меняется при перезапуске — как у localtunnel, но обычно стабильнее.
  • Named Tunnel: задайте CLOUDFLARE_TUNNEL_TOKEN и постоянный CONTROL_URL в .env
    (скрипт только держит туннель и health-check, без парсинга URL).

  python scripts/cloudflared_vercel_watch.py
  python scripts/cloudflared_vercel_watch.py --no-vercel
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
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

from streamer.proc_util import popen_flags  # noqa: E402

from scripts.localtunnel_vercel_watch import (  # noqa: E402
    _start_stdout_drain,
    acquire_watch_lock,
    local_worker_ok,
    publish_url,
    wait_tunnel_ready,
    watch_tunnel_loop,
    worker_listening,
)

CF_QUICK_URL_RE = re.compile(r"(https://[a-z0-9-]+\.trycloudflare\.com)", re.IGNORECASE)


def _cloudflared_bin() -> str:
    exe = shutil.which("cloudflared") or shutil.which("cloudflared.exe")
    if not exe:
        raise SystemExit(
            "cloudflared не найден. Установите: winget install Cloudflare.cloudflared "
            "или скачайте с https://developers.cloudflare.com/cloudflare-one/connections/connect-apps/install-and-setup/installation/"
        )
    return exe


def start_cloudflared(port: int) -> tuple[subprocess.Popen[str], bool]:
    """Запуск cloudflared. Второе значение: named tunnel (URL из .env)."""
    token = (os.getenv("CLOUDFLARE_TUNNEL_TOKEN") or "").strip()
    bin_path = _cloudflared_bin()
    if token:
        env = {**os.environ, "TUNNEL_TOKEN": token}
        proc = subprocess.Popen(
            [bin_path, "tunnel", "run"],
            cwd=ROOT,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            env=env,
            **popen_flags(),
        )
        return proc, True
    proc = subprocess.Popen(
        [bin_path, "tunnel", "--url", f"http://127.0.0.1:{port}"],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
        **popen_flags(),
    )
    return proc, False


def read_quick_tunnel_url(proc: subprocess.Popen[str], *, wait_sec: float = 120.0) -> str:
    assert proc.stdout is not None
    deadline = time.monotonic() + wait_sec
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"cloudflared завершился (код {proc.returncode}) до выдачи URL")
        line = proc.stdout.readline()
        if not line:
            time.sleep(0.2)
            continue
        print(line, end="", flush=True)
        m = CF_QUICK_URL_RE.search(line)
        if m:
            return m.group(1).rstrip("/")
    raise TimeoutError("не дождались trycloudflare.com URL от cloudflared")


def run_session(
    port: int,
    *,
    last_published: str,
    use_vercel: bool,
    dry_run: bool,
    deploy: bool,
    health_interval: float,
) -> tuple[str, str]:
    print(f"Запуск cloudflared → 127.0.0.1:{port}")
    proc, named = start_cloudflared(port)
    drain_stop = None
    try:
        if named:
            url = (os.getenv("CONTROL_URL") or "").strip().rstrip("/")
            if not url:
                raise RuntimeError(
                    "Named tunnel: задайте постоянный CONTROL_URL в .env "
                    "(публичный hostname туннеля)"
                )
            print(f"\n→ Named tunnel, CONTROL_URL={url}\n")
        else:
            url = read_quick_tunnel_url(proc)
            print(f"\n→ Quick Tunnel: {url}\n")
        print("  ждём доступность /health через туннель…", flush=True)
        wait_tunnel_ready(url)
        # после чтения URL stdout больше никто не читает: без draining-потока
        # PIPE заполняется и cloudflared блокируется (туннель «умирает» молча)
        drain_stop = _start_stdout_drain(proc)
        published = publish_url(
            url,
            last_published=last_published,
            use_vercel=use_vercel,
            dry_run=dry_run,
            deploy=deploy,
        )
        print(
            f"\nТуннель активен (health-check каждые {health_interval:.0f} с). Ctrl+C — остановить.\n"
        )
        reason = watch_tunnel_loop(proc, url, port, health_interval=health_interval)
        print(reason)
        return published, reason
    finally:
        if drain_stop is not None:
            drain_stop.set()
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()


def main() -> int:
    parser = argparse.ArgumentParser(description="cloudflared + синхронизация CONTROL_URL с Vercel")
    parser.add_argument("--port", type=int, default=int(os.getenv("CONTROL_PORT", "8080")))
    parser.add_argument("--no-vercel", action="store_true")
    parser.add_argument("--no-deploy", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--health-interval",
        type=float,
        default=float(os.getenv("CF_HEALTH_INTERVAL", "45")),
    )
    parser.add_argument("--restart-delay", type=float, default=5.0)
    args = parser.parse_args()
    lock_path = acquire_watch_lock()
    if lock_path is None:
        return 1

    try:
        if not worker_listening(args.port):
            print(
                f"Воркер не слушает 127.0.0.1:{args.port}. Сначала: python -m streamer.worker",
                file=sys.stderr,
            )
            return 1
        if not local_worker_ok(args.port):
            print("Воркер на порту есть, но /health не ok — проверьте окно воркера", file=sys.stderr)
            return 1

        last_published = (os.getenv("CONTROL_URL") or "").strip().rstrip("/")
        while True:
            try:
                last_published, _reason = run_session(
                    args.port,
                    last_published=last_published,
                    use_vercel=not args.no_vercel,
                    dry_run=args.dry_run,
                    deploy=not args.no_deploy,
                    health_interval=max(15.0, args.health_interval),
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
    finally:
        try:
            if lock_path.exists() and lock_path.read_text(encoding="utf-8").strip() == str(os.getpid()):
                lock_path.unlink(missing_ok=True)
        except OSError:
            pass


if __name__ == "__main__":
    raise SystemExit(main())