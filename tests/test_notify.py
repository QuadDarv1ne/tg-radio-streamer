from __future__ import annotations

import asyncio
from unittest.mock import patch

from streamer.notify import Notifier


def test_notifier_retries_without_html_on_400() -> None:
    calls: list[dict] = []

    class _Resp:
        def __init__(self, status: int) -> None:
            self.status = status

        async def text(self) -> str:
            return "bad request"

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args) -> None:
            return None

    class _Session:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args) -> None:
            return None

        def post(self, url: str, json: dict) -> _Resp:
            calls.append(json)
            if json.get("parse_mode") == "HTML":
                return _Resp(400)
            return _Resp(200)

    async def run() -> None:
        n = Notifier("token", {111})
        with patch("streamer.notify.aiohttp.ClientSession", return_value=_Session()):
            await n._send("🔴 <b>x</b>: упало")

    asyncio.run(run())
    assert len(calls) == 2
    assert calls[0].get("parse_mode") == "HTML"
    assert "parse_mode" not in calls[1]