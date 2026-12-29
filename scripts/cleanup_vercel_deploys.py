#!/usr/bin/env python3
"""Очистка старых деплоев Vercel: оставляем текущий + N последних production.

  python scripts/cleanup_vercel_deploys.py            # удалить старые, оставить 3
  python scripts/cleanup_vercel_deploys.py --keep 5
  python scripts/cleanup_vercel_deploys.py --dry-run  # только показать план

Смысл: watcher (localtunnel/cloudflared) при каждом новом URL туннеля делает
``vercel --prod`` — старые деплои копятся и захламляют проект.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from typing import Any

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from streamer.proc_util import popen_flags  # noqa: E402


def _vercel() -> str:
    import shutil

    exe = shutil.which("vercel") or shutil.which("vercel.cmd")
    if not exe:
        raise SystemExit("vercel CLI не найден: npm i -g vercel && vercel login")
    return exe


def list_deployments(cwd: str) -> list[dict[str, Any]]:
    """Список деплоев через `vercel ls --json`."""
    proc = subprocess.run(
        [_vercel(), "ls", "--json"],
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        shell=False,
        **popen_flags(),
    )
    out = (proc.stdout or "").strip()
    if proc.returncode != 0 or not out.startswith("{"):
        raise SystemExit(f"vercel ls --json failed:\n{proc.stderr or proc.stdout}")
    data: dict[str, Any] = __import__("json").loads(out)
    return list(data.get("deployments") or [])


def plan_cleanup(deployments: list[dict[str, Any]], *, keep: int) -> list[dict[str, Any]]:
    """Деплои на удаление: всё, кроме current и keep-1 последних production.

    Preview-деплои не считаются в keep и удаляются всегда (устаревшие превью
    не нужны), production — только если они не current и вышли за квоту.
    """
    prods = [d for d in deployments if d.get("target") == "production"]
    # стабильный порядок: от старых к новым
    prods.sort(key=lambda d: d.get("createdAt") or 0)
    prod_keep_ids = {d["id"] for d in prods[-keep:] if d.get("id")}
    prod_keep_ids |= {d["id"] for d in prods if d.get("current") and d.get("id")}

    to_delete: list[dict[str, Any]] = []
    for d in deployments:
        did = d.get("id")
        if not did:
            continue
        if d.get("target") == "production":
            if did not in prod_keep_ids:
                to_delete.append(d)
        else:
            # preview удаляем, если он не current (current бывает только у prod)
            to_delete.append(d)
    return to_delete


def remove_deployments(ids: list[str], cwd: str) -> int:
    """Удаление по ID; --safe пропустит деплои с активным alias. Возврат: сколько удалено."""
    if not ids:
        return 0
    vercel = _vercel()
    removed = 0
    for did in ids:
        cmd = [vercel, "remove", did, "--safe", "--confirm-name", did]
        proc = subprocess.run(
            cmd,
            cwd=cwd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            shell=False,
            **popen_flags(),
        )
        out = (proc.stdout or "") + (proc.stderr or "")
        if proc.returncode == 0:
            removed += 1
            print(f"  удалён {did}")
        else:
            print(f"  пропущен {did}: {out.strip().splitlines()[-1] if out.strip() else 'unknown error'}")
    return removed


def main() -> int:
    parser = argparse.ArgumentParser(description="Очистка старых деплоев Vercel")
    parser.add_argument("--keep", type=int, default=3, help="сколько последних production хранить")
    parser.add_argument("--dry-run", action="store_true", help="только показать план")
    args = parser.parse_args()

    cwd = str(__import__("pathlib").Path(__file__).resolve().parents[1])
    deployments = list_deployments(cwd)
    to_delete = plan_cleanup(deployments, keep=args.keep)
    if not to_delete:
        print(f"Чисто: {len(deployments)} деплоев, удалять нечего (keep={args.keep})")
        return 0

    print(f"К удалению {len(to_delete)} из {len(deployments)} (keep={args.keep}):")
    for d in to_delete:
        env = d.get("target") or "preview"
        print(f"  {d['id']}  {env:10s}")
    if args.dry_run:
        print("(dry-run) ничего не удалено")
        return 0
    removed = remove_deployments([d["id"] for d in to_delete], cwd)
    print(f"Удалено {removed} из {len(to_delete)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
