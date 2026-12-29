"""scripts/doctor.py"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "doctor.py"


def _load():
    spec = importlib.util.spec_from_file_location("doctor", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


def test_run_checks_token_ok(tmp_path, monkeypatch) -> None:
    mod = _load()
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:ABC")
    monkeypatch.setenv("CONTROL_URL", "")
    monkeypatch.setenv("CONTROL_TOKEN", "local-test")
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.delenv("ADMIN_IDS", raising=False)
    from bot.stations import STATIONS

    art = tmp_path / "art"
    art.mkdir()
    for st in STATIONS:
        (art / f"{st.id}.jpg").write_bytes(b"\xff\xd8\xff" + b"x" * 20)

    body = json.dumps({"ok": True, "result": {"id": 1, "username": "bot"}}).encode()

    class _Resp:
        def read(self) -> bytes:
            return body

        def __enter__(self):
            return self

        def __exit__(self, *args) -> None:
            return None

    with (
        patch("urllib.request.urlopen", return_value=_Resp()),
        patch.object(mod, "_local_port_open", return_value=False),
    ):
        rows, failures = mod.run_checks()
    assert failures == 0
    assert any(r["check"] == "TELEGRAM_BOT_TOKEN" and r["ok"] for r in rows)


def test_check_ffmpeg_empty_stdout_is_ok() -> None:
    from types import SimpleNamespace
    from unittest.mock import patch

    mod = _load()
    with patch("subprocess.run", return_value=SimpleNamespace(returncode=0, stdout="")):
        ok, detail = mod._check_ffmpeg("ffmpeg")
    assert ok and detail


def test_doctor_main_json(monkeypatch) -> None:
    from unittest.mock import patch

    mod = _load()
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "")
    monkeypatch.setenv("CONTROL_URL", "")
    saved = sys.argv
    try:
        sys.argv = ["doctor.py", "--json"]
        with patch.object(mod, "_local_port_open", return_value=False):
            assert mod.main() == 1
    finally:
        sys.argv = saved
