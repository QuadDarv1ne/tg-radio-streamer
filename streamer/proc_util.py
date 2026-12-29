"""Помощники для дочерних процессов: единый способ убивать дерево процессов
и не показывать лишние окна консоли на Windows.

CREATE_NO_WINDOW обязателен для всех subprocess-вызовов (taskkill, powershell,
npx, vercel, ffmpeg/ffprobe): иначе каждый вызов на Windows мигает/открывает
лишнее окно терминала.
"""

from __future__ import annotations

import asyncio
import os
import subprocess


def creation_flags() -> int:
    """CREATE_NO_WINDOW на Windows, 0 на остальных ОС."""
    return getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0


def popen_flags() -> dict:
    """kwargs для subprocess.Popen/run и asyncio.create_subprocess_exec."""
    flags = creation_flags()
    return {"creationflags": flags} if flags else {}


def kill_process_tree(pid: int) -> None:
    """Убить процесс вместе с потомками (Windows: taskkill /T, иначе SIGTERM)."""
    if pid <= 0:
        return
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(pid)],
            capture_output=True,
            check=False,
            **popen_flags(),
        )
        return
    try:
        os.kill(pid, 15)
    except OSError:
        pass


async def kill_process_tree_async(pid: int) -> None:
    """kill_process_tree вне event loop: taskkill на Windows занимает до секунды."""
    await asyncio.to_thread(kill_process_tree, pid)
