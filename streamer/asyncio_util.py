"""Помощники asyncio (в первую очередь шум ProactorEventLoop на Windows)."""
from __future__ import annotations

import logging
import os

_LOG = logging.getLogger(__name__)


class _SuppressProactorShutdownNoise(logging.Filter):
    """WinError 10022 в _call_connection_lost — известный шум CPython, не сбой воркера."""

    def filter(self, record: logging.LogRecord) -> bool:
        if record.name != "asyncio":
            return True
        text = record.getMessage()
        return not ("WinError 10022" in text and "_call_connection_lost" in text)


def install_windows_asyncio_log_filter() -> None:
    if os.name != "nt":
        return
    logging.getLogger("asyncio").addFilter(_SuppressProactorShutdownNoise())