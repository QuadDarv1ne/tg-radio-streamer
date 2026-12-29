"""bot.worker_monitor — probe_worker и evaluate."""

from __future__ import annotations

from bot.worker_monitor import evaluate_status, probe_worker, stalled_target_names


def test_stalled_names() -> None:
    data = {
        "ok": True,
        "targets": [
            {"name": "a", "enabled": True, "running": False},
            {"name": "b", "enabled": True, "running": True},
        ],
    }
    assert stalled_target_names(data) == ["a"]
    assert evaluate_status(data, expect_running=True) == 1


def test_probe_worker_unreachable() -> None:
    result = probe_worker("http://127.0.0.1:1", "", timeout=0.3)
    assert result.ok is False
    assert result.code == 1
