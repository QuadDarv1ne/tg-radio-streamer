"""Чтение хвоста лог-файлов ffmpeg (для /logs и API)."""
from __future__ import annotations

import os


def tail_lines(path: str, *, max_lines: int = 20, read_bytes: int = 24_000) -> str:
    """Последние max_lines строк файла; при отсутствии файла — пустая строка."""
    max_lines = max(1, min(max_lines, 50))
    try:
        with open(path, "rb") as fh:
            fh.seek(0, os.SEEK_END)
            size = fh.tell()
            fh.seek(max(0, size - read_bytes))
            raw = fh.read().decode("utf-8", errors="replace")
    except OSError:
        return ""
    lines = raw.splitlines()
    return "\n".join(lines[-max_lines:])