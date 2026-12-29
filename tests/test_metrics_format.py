"""Команда /summary — формат сводки."""

from __future__ import annotations

from bot.metrics_format import format_metrics_summary


def test_summary_counts_and_stalled() -> None:
    text = format_metrics_summary(
        {
            "source": "https://x/aac",
            "worker_uptime": 3661,
            "targets": [
                {"name": "a", "running": True, "enabled": True, "restarts": 1},
                {"name": "b", "running": False, "enabled": True, "restarts": 3},
            ],
        }
    )
    assert "Эфир: <b>1</b>" in text
    assert "Рестартов (сумма): <b>4</b>" in text
    assert "b" in text and "⚠️" in text
    assert "/metrics" in text
