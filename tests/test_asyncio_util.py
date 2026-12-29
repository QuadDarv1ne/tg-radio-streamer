from __future__ import annotations

import logging

from streamer.asyncio_util import _SuppressProactorShutdownNoise


def test_asyncio_filter_drops_known_proactor_noise() -> None:
    filt = _SuppressProactorShutdownNoise()
    record = logging.LogRecord(
        name="asyncio",
        level=logging.ERROR,
        pathname="",
        lineno=0,
        msg="Exception in callback _ProactorBasePipeTransport._call_connection_lost()\nOSError: [WinError 10022]",
        args=(),
        exc_info=None,
    )
    assert filt.filter(record) is False


def test_asyncio_filter_drops_noise_via_exc_info() -> None:
    filt = _SuppressProactorShutdownNoise()
    try:
        raise OSError(10022, "invalid argument", None, 10022)
    except OSError:
        import sys

        exc_info = sys.exc_info()
    record = logging.LogRecord(
        name="asyncio",
        level=logging.ERROR,
        pathname="",
        lineno=0,
        msg="Exception in callback _ProactorBasePipeTransport._call_connection_lost()",
        args=(),
        exc_info=exc_info,
    )
    assert filt.filter(record) is False


def test_asyncio_filter_keeps_other_errors() -> None:
    filt = _SuppressProactorShutdownNoise()
    record = logging.LogRecord(
        name="asyncio",
        level=logging.ERROR,
        pathname="",
        lineno=0,
        msg="something else broke",
        args=(),
        exc_info=None,
    )
    assert filt.filter(record) is True
