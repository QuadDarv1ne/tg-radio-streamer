"""Мелкие утилиты для работы с файловой системой."""

from __future__ import annotations

import os


def file_mtime(path: str) -> float | None:
    try:
        return os.path.getmtime(path)
    except OSError:
        return None
