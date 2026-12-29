#!/usr/bin/env python3
"""Добавить CONTROL_URL и CONTROL_TOKEN в Vercel Production из .env (нужен vercel login).

  python scripts/push_vercel_env.py
  python scripts/push_vercel_env.py --dry-run

После успеха: Vercel → Deployments → Redeploy (или vercel --prod).
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from streamer.proc_util import popen_flags  # noqa: E402

try:
    from dotenv import load_dotenv

    load_dotenv(os.path.join(ROOT, ".env"))
except ImportError:
    pass


def _public_control_url() -> str:
    url = (os.getenv("CONTROL_URL") or "").strip()
    if url and "127.0.0.1" not in url and "localhost" not in url:
        return url
    tunnel = (os.getenv("CONTROL_TUNNEL_URL") or "").strip()
    if tunnel:
        return tunnel
    return "http://194.156.98.164:8080"


def _vercel() -> str:
    exe = shutil.which("vercel") or shutil.which("vercel.cmd")
    if not exe:
        raise SystemExit("vercel CLI не найден: npm i -g vercel && vercel login")
    return exe


def set_vercel_env(name: str, value: str, *, dry_run: bool) -> None:
    if not value:
        raise SystemExit(f"Пустое значение для {name} — проверьте .env")
    print(f"  + {name} (production)")
    if dry_run:
        return
    vercel = _vercel()
    proc = subprocess.run(
        [vercel, "env", "add", name, "production", "--value", value, "--yes", "--force", "--sensitive"],
        cwd=ROOT,
        capture_output=True,
        **popen_flags(),
    )
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or b"").decode("utf-8", errors="replace")
        if "already exists" in err.lower() or "overwrite" in err.lower():
            proc2 = subprocess.run(
                [vercel, "env", "rm", name, "production", "--yes"],
                cwd=ROOT,
                capture_output=True,
                **popen_flags(),
            )
            if proc2.returncode != 0:
                raise SystemExit(f"не удалось удалить старый {name}: {proc2.stderr!r}")
            proc = subprocess.run(
                [vercel, "env", "add", name, "production", "--value", value, "--yes", "--force", "--sensitive"],
                cwd=ROOT,
                capture_output=True,
                **popen_flags(),
            )
        if proc.returncode != 0:
            raise SystemExit(f"vercel env add {name} failed:\n{proc.stderr.decode()}")


def push_control_url(
    url: str,
    *,
    dry_run: bool = False,
    deploy: bool = True,
    push_token: bool = True,
) -> None:
    """Записать CONTROL_URL в Vercel Production; опционально токен и redeploy."""
    print("Vercel Production:")
    set_vercel_env("CONTROL_URL", url, dry_run=dry_run)
    if push_token:
        token = (os.getenv("CONTROL_TOKEN") or "").strip()
        set_vercel_env("CONTROL_TOKEN", token, dry_run=dry_run)
    if dry_run or not deploy:
        if dry_run:
            print("\n(dry-run) redeploy: vercel --prod")
        return
    print("\nЗапуск production deploy...")
    vercel = _vercel()
    proc = subprocess.run([vercel, "--prod", "--yes"], cwd=ROOT, **popen_flags())
    if proc.returncode != 0:
        raise SystemExit(proc.returncode)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--control-url", default="", help="переопределить CONTROL_URL")
    parser.add_argument("--no-deploy", action="store_true")
    parser.add_argument("--url-only", action="store_true", help="не трогать CONTROL_TOKEN")
    args = parser.parse_args()

    url = (args.control_url or "").strip() or _public_control_url()
    push_control_url(
        url,
        dry_run=args.dry_run,
        deploy=not args.no_deploy,
        push_token=not args.url_only,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
