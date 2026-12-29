"""Помощники asyncio (в первую очередь шум ProactorEventLoop на Windows)."""

from __future__ import annotations

import logging
import os
import traceback
from typing import Any

_LOG = logging.getLogger(__name__)


def _is_proactor_shutdown_noise(exc: BaseException | None, message: str) -> bool:
    if "_call_connection_lost" not in message:
        return False
    if isinstance(exc, OSError) and getattr(exc, "winerror", None) == 10022:
        return True
    if exc is not None:
        return False
    return "WinError 10022" in message


class _SuppressProactorShutdownNoise(logging.Filter):
    """WinError 10022 в _call_connection_lost — известный шум CPython, не сбой воркера."""

    def filter(self, record: logging.LogRecord) -> bool:
        if record.name != "asyncio":
            return True
        text = record.getMessage()
        if record.exc_info:
            text += "".join(traceback.format_exception(*record.exc_info))
        if record.exc_text:
            text += record.exc_text
        if "WinError 10022" in text and "_call_connection_lost" in text:
            return False
        return True


def install_windows_proactor_exception_handler(loop) -> None:
    """Не логировать шум Proactor при закрытии pipe/сокета (callback connection_lost)."""
    if os.name != "nt":
        return
    previous = loop.get_exception_handler()

    def handler(context: dict[str, Any]) -> None:
        exc = context.get("exception")
        msg = str(context.get("message", ""))
        if _is_proactor_shutdown_noise(exc if isinstance(exc, BaseException) else None, msg):
            return
        if previous is not None:
            previous(context)
        else:
            loop.default_exception_handler(context)

    loop.set_exception_handler(handler)


def install_windows_asyncio_log_filter() -> None:
    if os.name != "nt":
        return
    logging.getLogger("asyncio").addFilter(_SuppressProactorShutdownNoise())
