"""Проверки localtunnel watcher (без реального туннеля)."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

from scripts.localtunnel_vercel_watch import LT_URL_RE, acquire_watch_lock, tunnel_health, worker_listening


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


def test_watch_lock_atomic(tmp_path: Path) -> None:
    """Атомарный lock: живой PID блокирует, мёртвый заменяется."""
    from scripts import localtunnel_vercel_watch as lt

    with patch.object(lt, "ROOT", tmp_path):
        lock = tmp_path / "data" / ".tunnel_watch.lock"
        lock.parent.mkdir(parents=True, exist_ok=True)

        # нет lock — создаётся
        with patch.object(lt, "_pid_alive", return_value=True):
            assert acquire_watch_lock() == lock
            assert lock.read_text(encoding="utf-8") == str(lt.os.getpid())

        # живой PID (не мы) — второй вызов отказывает
        lock.write_text("999999", encoding="utf-8")
        with patch.object(lt, "_pid_alive", return_value=True):
            assert acquire_watch_lock() is None
            assert lock.read_text(encoding="utf-8") == "999999"

        # мёртвый PID — lock заменяется
        with patch.object(lt, "_pid_alive", return_value=False):
            assert acquire_watch_lock() == lock
            assert lock.read_text(encoding="utf-8") == str(lt.os.getpid())
