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


def _add(name: str, value: str, *, dry_run: bool) -> None:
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
    )
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or b"").decode("utf-8", errors="replace")
        if "already exists" in err.lower() or "overwrite" in err.lower():
            proc2 = subprocess.run(
                [vercel, "env", "rm", name, "production", "--yes"],
                cwd=ROOT,
                capture_output=True,
            )
            if proc2.returncode != 0:
                raise SystemExit(f"не удалось удалить старый {name}: {proc2.stderr!r}")
            proc = subprocess.run(
                [vercel, "env", "add", name, "production", "--value", value, "--yes", "--force", "--sensitive"],
                cwd=ROOT,
                capture_output=True,
            )
        if proc.returncode != 0:
            raise SystemExit(f"vercel env add {name} failed:\n{proc.stderr.decode()}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    token = (os.getenv("CONTROL_TOKEN") or "").strip()
    url = _public_control_url()

    print("Vercel Production env из .env:")
    _add("CONTROL_URL", url, dry_run=args.dry_run)
    _add("CONTROL_TOKEN", token, dry_run=args.dry_run)

    if args.dry_run:
        print("\n(dry-run) Затем: vercel --prod  или Redeploy в UI")
        return 0

    print("\nЗапуск production deploy...")
    vercel = _vercel()
    proc = subprocess.run([vercel, "--prod", "--yes"], cwd=ROOT)
    return proc.returncode


if __name__ == "__main__":
    raise SystemExit(main())