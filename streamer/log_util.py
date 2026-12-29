"""Чтение хвоста лог-файлов ffmpeg (для /logs и API)."""

from __future__ import annotations

import os
import time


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


def truncate_log_if_large(path: str, max_bytes: int) -> bool:
    """Обрезать разросшийся лог, оставив хвост (половина лимита).

    Стрим 24/7 при циклических обрывах может писать мегабайты в сутки —
    без обрезки data/logs растёт безгранично. Вызывается перед новым спавном,
    когда старый ffmpeg уже остановлен. Возвращает True, если обрезали.
    """
    if max_bytes <= 0:
        return False
    try:
        size = os.path.getsize(path)
        if size <= max_bytes:
            return False
        keep = max_bytes // 2
        with open(path, "rb") as fh:
            fh.seek(size - keep)
            fh.readline()  # оборвать по началу строки
            data = fh.read()
        tmp = path + ".trunc"
        with open(tmp, "wb") as fh:
            fh.write(b"[log truncated %d bytes]\n" % (size - keep))
            fh.write(data)
        os.replace(tmp, path)
        return True
    except OSError:
        # файл может быть занят живым ffmpeg (зомби на Windows) — не критично
        return False


def prune_logs_by_age(log_dir: str, max_age_days: int) -> list[str]:
    """Удалить *.log в каталоге старше max_age_days (по mtime).

    Ротация по возрасту: данные эфира недельной давности никому не нужны,
    а логи при частых рестартах плодятся. 0 — ротация выключена.
    Вызывается перед новым спавном (тот же момент, что и обрезка по размеру).
    Возвращает список удалённых имён файлов.
    """
    if max_age_days <= 0:
        return []
    try:
        cutoff = time.time() - max_age_days * 86400
    except (OverflowError, OSError):
        return []
    removed: list[str] = []
    try:
        names = os.listdir(log_dir)
    except OSError:
        return []
    for name in names:
        if not name.endswith(".log"):
            continue
        path = os.path.join(log_dir, name)
        try:
            if os.path.getmtime(path) >= cutoff:
                continue
            os.remove(path)
            removed.append(name)
        except OSError:
            continue  # занят живым процессом — не критично
    return removed
