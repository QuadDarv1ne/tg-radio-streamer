"""scripts/watch_worker.py — восстановление и алерты."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "watch_worker.py"


def _load():
    spec = importlib.util.spec_from_file_location("watch_worker", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


def test_recovery_notification(tmp_path, monkeypatch) -> None:
    mod = _load()
    state_file = tmp_path / "watch_worker.json"
    state_file.write_text(json.dumps({"last_ok": False}), encoding="utf-8")
    monkeypatch.setattr(mod, "_state_path", lambda _: state_file)

    class _Result:
        ok = True
        message = "ok"
        data = {}

    notified: list[str] = []

    monkeypatch.setattr(mod, "probe_worker", lambda *a, **k: _Result())
    monkeypatch.setattr(mod, "notify_admins", lambda t, ids, text: notified.append(text))

    saved = sys.argv
    try:
        sys.argv = [
            "watch_worker.py",
            "--url",
            "http://w",
            "--bot-token",
            "1:token",
            "--admin-ids",
            "42",
            "--data-dir",
            str(tmp_path),
        ]
        assert mod.main() == 0
    finally:
        sys.argv = saved
    assert notified and "🟢" in notified[0]
    assert json.loads(state_file.read_text(encoding="utf-8"))["last_ok"] is True
