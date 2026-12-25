"""Проверки localtunnel watcher (без реального туннеля)."""
from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

from scripts.localtunnel_vercel_watch import LT_URL_RE, tunnel_health, worker_listening


def test_lt_url_regex() -> None:
    m = LT_URL_RE.search("your url is: https://foo-bar.loca.lt\n")
    assert m and m.group(1) == "https://foo-bar.loca.lt"


def test_tunnel_health_ok() -> None:
    body = json.dumps({"ok": True}).encode()
    resp = MagicMock()
    resp.status = 200
    resp.__enter__ = lambda s: s
    resp.__exit__ = MagicMock(return_value=False)
    resp.read.return_value = body
    with patch("urllib.request.urlopen", return_value=resp):
        assert tunnel_health("https://x.loca.lt") is True


def test_tunnel_health_fail() -> None:
    with patch("urllib.request.urlopen", side_effect=OSError("502")):
        assert tunnel_health("https://x.loca.lt") is False


def test_worker_listening_free_port() -> None:
    with patch("socket.socket") as sock_cls:
        inst = sock_cls.return_value.__enter__.return_value
        inst.connect_ex.return_value = 1
        assert worker_listening(59999) is False