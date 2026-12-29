"""Резервное копирование targets.json и source.txt в data/backups/."""

from __future__ import annotations

import logging
import shutil
from datetime import datetime, timezone
from pathlib import Path

log = logging.getLogger(__name__)

BACKUP_FILES = ("targets.json", "source.txt")


def backup_data_dir(data_dir: str, *, keep: int = 20, reason: str = "") -> Path | None:
    """Копирует конфигурационные файлы в подкаталог backups/. Возвращает путь или None."""
    data = Path(data_dir)
    if not data.is_dir():
        return None
    suffix = f"-{reason}" if reason else ""
    # timezone.utc вместо datetime.UTC: Netlify-функции работают на python3.8
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")  # noqa: UP017
    dest = data / "backups" / f"{stamp}{suffix}"
    dest.mkdir(parents=True, exist_ok=True)
    copied = 0
    for name in BACKUP_FILES:
        src = data / name
        if src.is_file():
            shutil.copy2(src, dest / name)
            copied += 1
    if copied == 0:
        try:
            dest.rmdir()
        except OSError:
            pass
        return None
    _prune_old_backups(data / "backups", keep)
    log.info("Бэкап data: %s (%s файлов)", dest, copied)
    return dest


def _prune_old_backups(backups_root: Path, keep: int) -> None:
    if keep <= 0 or not backups_root.is_dir():
        return
    entries = sorted((p for p in backups_root.iterdir() if p.is_dir()), key=lambda p: p.name)
    for old in entries[: max(0, len(entries) - keep)]:
        shutil.rmtree(old, ignore_errors=True)
