"""bot.webhook_app — health без Telegram."""
from __future__ import annotations

import pytest
from bot.config import BotConfig
from bot.webhook_app import create_webhook_app
from fastapi.testclient import TestClient


@pytest.fixture
def client(monkeypatch) -> TestClient:
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:ABC")
    monkeypatch.setenv("CONTROL_URL", "")
    cfg = BotConfig()
    return TestClient(create_webhook_app(cfg))


def test_health_route(client: TestClient) -> None:
    for path in ("/health", "/api/index", "/"):
        resp = client.get(path)
        assert resp.status_code == 200
        data = resp.json()
        assert data.get("ok") is True
        assert "worker" in data


def test_health_includes_worker_probe(monkeypatch) -> None:
    from unittest.mock import MagicMock

    from bot.config import BotConfig
    from bot.webhook_app import create_webhook_app

    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:ABC")
    monkeypatch.setenv("CONTROL_URL", "http://worker.test")
    monkeypatch.setenv("CONTROL_TOKEN", "t")

    import bot.webhook_app as wh

    mock_result = MagicMock()
    mock_result.ok = True
    mock_result.message = "ok"
    mock_result.data = {"running_streams": 2, "targets_total": 2}
    monkeypatch.setattr(wh, "probe_worker", lambda *a, **k: mock_result)

    c = TestClient(create_webhook_app(BotConfig()))
    data = c.get("/health").json()
    assert data["worker"]["ok"] is True
    assert data["worker"]["running_streams"] == 2


def test_webhook_invalid_json_still_ok(monkeypatch) -> None:
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:ABC")
    monkeypatch.setenv("WEBHOOK_SECRET", "")
    monkeypatch.setenv("CONTROL_URL", "")
    c = TestClient(create_webhook_app(BotConfig()))
    resp = c.post("/webhook", content=b"not json", headers={"Content-Type": "application/json"})
    assert resp.status_code == 200
    assert resp.json().get("ok") is True


def test_webhook_rejects_bad_secret(client: TestClient, monkeypatch) -> None:
    monkeypatch.setenv("WEBHOOK_SECRET", "s3cret")
    cfg = BotConfig()
    c = TestClient(create_webhook_app(cfg))
    resp = c.post("/webhook", json={"update_id": 1}, headers={})
    assert resp.status_code == 401