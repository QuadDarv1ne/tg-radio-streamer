"""Скрипт scripts/check_worker.py и функции проверки."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "check_worker.py"


def _load_check_worker():
    spec = importlib.util.spec_from_file_location("check_worker", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


def test_control_http_loca_lt_bypass_header() -> None:
    from bot.control_http import control_request_headers

    headers = control_request_headers("https://foo.loca.lt", "secret")
    assert headers["Bypass-Tunnel-Reminder"] == "true"
    assert headers["X-Control-Token"] == "secret"


def test_check_worker_health_ok() -> None:
    payload = {"ok": True, "running_streams": 1, "targets_total": 2}
    body = json.dumps(payload).encode()

    class _Resp:
        def read(self) -> bytes:
            return body

        def __enter__(self):
            return self

        def __exit__(self, *args) -> None:
            return None

    mod = _load_check_worker()
    with patch("urllib.request.urlopen", return_value=_Resp()):
        saved = sys.argv
        try:
            sys.argv = ["check_worker.py", "http://127.0.0.1:8080"]
            assert mod.main() == 0
        finally:
            sys.argv = saved


def test_check_worker_http_error() -> None:
    import urllib.error

    def _fail(*args, **kwargs):
        err = urllib.error.HTTPError("http://x/health", 401, "nope", {}, None)
        err.fp = type("R", (), {"read": lambda self: b"denied"})()
        raise err

    mod = _load_check_worker()
    with patch("urllib.request.urlopen", side_effect=_fail):
        saved = sys.argv
        try:
            sys.argv = ["check_worker.py", "http://127.0.0.1:8080"]
            assert mod.main() == 1
        finally:
            sys.argv = saved


def test_evaluate_status_expect_running() -> None:
    mod = _load_check_worker()
    st = {
        "ok": True,
        "targets": [
            {"name": "a", "enabled": True, "running": False},
            {"name": "b", "enabled": False, "running": False},
        ],
    }
    assert mod.evaluate_status(st, expect_running=True) == 1
    assert mod.evaluate_status(st, expect_running=False) == 0


def test_evaluate_health_strict() -> None:
    mod = _load_check_worker()
    assert mod.evaluate_health({"ok": True, "running_streams": 0, "targets_total": 2}, strict_streams=True) == 1
    assert mod.evaluate_health({"ok": True, "running_streams": 0, "targets_total": 2}, strict_streams=False) == 0


def test_expect_running_uses_status_endpoint() -> None:
    payload = {"ok": True, "targets": [{"name": "tg", "enabled": True, "running": True}]}
    body = json.dumps(payload).encode()

    class _Resp:
        def read(self) -> bytes:
            return body

        def __enter__(self):
            return self

        def __exit__(self, *args) -> None:
            return None

    mod = _load_check_worker()
    calls: list[str] = []

    def _urlopen(req, timeout=15):
        calls.append(req.full_url)
        return _Resp()

    with patch("urllib.request.urlopen", side_effect=_urlopen):
        saved = sys.argv
        try:
            sys.argv = ["check_worker.py", "http://127.0.0.1:8080", "--expect-running"]
            assert mod.main() == 0
        finally:
            sys.argv = saved
    assert calls[0].endswith("/status")
