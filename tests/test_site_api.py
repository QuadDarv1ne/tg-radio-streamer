"""bot.site_api — API для статического сайта: метрики, статус, станции.

Сайт не должен знать адрес и токен воркера, поэтому всё идёт через эти
маршруты, а токен проверяется здесь же (иначе любой прохожий включил бы эфир).
"""

from __future__ import annotations

from typing import Any

import pytest
from bot.config import BotConfig
from bot.controller import Controller, ControllerError
from bot.site_api import TOKEN_HEADER
from bot.webhook_app import create_webhook_app
from fastapi.testclient import TestClient

TOKEN = "site-token"


class FakeController(Controller):
    """Контроллер с записью вызовов: проверяем, что маршрут зовёт именно его."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[Any, ...]]] = []
        self._favorites: list[str] = ["rp_main"]

    async def status(self) -> dict[str, Any]:
        self.calls.append(("status", ()))
        return {
            "ok": True,
            "source": "https://example.test/stream",
            "worker_uptime": 120,
            "targets": [{"name": "hizhina", "running": True, "enabled": True, "restarts": 0, "uptime": 100}],
        }

    async def start(self, name: str | None = None) -> dict[str, Any]:
        raise NotImplementedError

    async def stop(self, name: str | None = None) -> dict[str, Any]:
        raise NotImplementedError

    async def toggle(self, name: str) -> dict[str, Any]:
        raise NotImplementedError

    async def add_target(self, name: str, url: str) -> dict[str, Any]:
        raise NotImplementedError

    async def remove_target(self, name: str) -> dict[str, Any]:
        raise NotImplementedError

    async def set_target_preset(self, name: str, preset: str) -> dict[str, Any]:
        raise NotImplementedError

    async def set_target_source(self, name: str, url: str) -> dict[str, Any]:
        self.calls.append(("set_target_source", (name, url)))
        return {"ok": True, "name": name}

    async def set_platform_source(self, platform: str, url: str) -> dict[str, Any]:
        self.calls.append(("set_platform_source", (platform, url)))
        return {"ok": True}

    async def set_source(self, url: str) -> dict[str, Any]:
        raise NotImplementedError

    async def target_log(self, name: str, lines: int = 20) -> str:
        raise NotImplementedError

    async def reload_from_disk(self) -> dict[str, Any]:
        raise NotImplementedError

    async def station_health(self) -> dict[str, Any]:
        raise NotImplementedError

    async def events(self, count: int = 20) -> list[dict[str, Any]]:
        self.calls.append(("events", (count,)))
        return [{"ts": 1, "kind": "reload", "name": "", "detail": ""}]

    async def probe_stations(self) -> dict[str, Any]:
        raise NotImplementedError

    async def favorites(self) -> list[str]:
        return list(self._favorites)

    async def playlists(self) -> list[dict[str, Any]]:
        return []

    async def toggle_favorite(self, station_id: str) -> list[str]:
        self.calls.append(("toggle_favorite", (station_id,)))
        if station_id in self._favorites:
            self._favorites.remove(station_id)
        else:
            self._favorites.append(station_id)
        return list(self._favorites)

    async def metrics_text(self) -> str:
        self.calls.append(("metrics_text", ()))
        return "# HELP tg_radio_cpu_percent CPU.\ntg_radio_cpu_percent 12.5\n"


@pytest.fixture
def ctrl() -> FakeController:
    return FakeController()


@pytest.fixture
def client(monkeypatch, ctrl: FakeController) -> TestClient:
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:ABC")
    monkeypatch.setenv("CONTROL_URL", "http://worker.test")
    monkeypatch.setenv("CONTROL_TOKEN", TOKEN)
    import bot.webhook_app as wh

    monkeypatch.setattr(wh, "make_controller", lambda cfg: ctrl)
    return TestClient(create_webhook_app(BotConfig()))


def auth() -> dict[str, str]:
    return {TOKEN_HEADER: TOKEN}


def test_status_requires_token(client: TestClient) -> None:
    assert client.get("/api/status").status_code == 401
    assert client.get("/api/status", headers={TOKEN_HEADER: "wrong"}).status_code == 401
    resp = client.get("/api/status", headers=auth())
    assert resp.status_code == 200
    assert resp.json()["targets"][0]["name"] == "hizhina"


def test_metrics_returns_prometheus_text(client: TestClient) -> None:
    resp = client.get("/api/metrics", headers=auth())
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/plain")
    assert "tg_radio_cpu_percent 12.5" in resp.text


def test_metrics_without_token_is_rejected(client: TestClient) -> None:
    assert client.get("/api/metrics").status_code == 401


def test_stations_catalog_has_no_stream_urls(client: TestClient) -> None:
    resp = client.get("/api/stations", headers=auth())
    assert resp.status_code == 200
    data = resp.json()
    assert data["ok"] is True
    assert "rp_main" in data["favorites"]
    stations = data["stations"]
    assert stations, "каталог не пуст"
    for st in stations:
        assert set(st) == {"id", "title", "genre", "nativeAac", "favorite"}
        assert "url" not in st
    assert next(s for s in stations if s["id"] == "rp_main")["favorite"] is True


def test_set_station_resolves_id_to_stream_url(client: TestClient, ctrl: FakeController) -> None:
    resp = client.post("/api/station", json={"target": "hizhina", "station_id": "rp_main"}, headers=auth())
    assert resp.status_code == 200
    assert resp.json()["ok"] is True
    call = next(c for c in ctrl.calls if c[0] == "set_target_source")
    assert call[1][0] == "hizhina"
    assert call[1][1].startswith("http")


def test_set_station_rejects_unknown_id(client: TestClient) -> None:
    resp = client.post("/api/station", json={"target": "hizhina", "station_id": "нет-такой"}, headers=auth())
    assert resp.status_code == 404


def test_set_station_requires_token(client: TestClient) -> None:
    resp = client.post("/api/station", json={"target": "hizhina", "station_id": "rp_main"})
    assert resp.status_code == 401


def test_toggle_favorite(client: TestClient, ctrl: FakeController) -> None:
    resp = client.post("/api/favorite", json={"station_id": "rp_aac"}, headers=auth())
    assert resp.status_code == 200
    assert "rp_aac" in resp.json()["favorites"]


def test_toggle_favorite_normalizes_worker_dict(monkeypatch, ctrl: FakeController) -> None:
    """Реальный контроллер (Local/Remote) возвращает ответ воркера целиком:
    dict {"ok", "id", "added", "favorites": [...]}. Сайт должен отдавать
    плоский список id — иначе звезда на сайте не переключается (app.js ждёт
    Array.isArray(data.favorites))."""

    class WorkerStyle(FakeController):
        async def toggle_favorite(self, station_id: str) -> dict[str, Any]:
            await super().toggle_favorite(station_id)
            return {"ok": True, "id": station_id, "added": True, "favorites": list(self._favorites)}

    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:ABC")
    monkeypatch.setenv("CONTROL_URL", "http://worker.test")
    monkeypatch.setenv("CONTROL_TOKEN", TOKEN)
    import bot.webhook_app as wh

    worker_ctrl = WorkerStyle()
    monkeypatch.setattr(wh, "make_controller", lambda cfg: worker_ctrl)
    c = TestClient(create_webhook_app(BotConfig()))
    resp = c.post("/api/favorite", json={"station_id": "rp_aac"}, headers=auth())
    assert resp.status_code == 200
    data = resp.json()
    assert isinstance(data["favorites"], list)
    assert "rp_aac" in data["favorites"]


def test_api_closed_without_control_token(monkeypatch, ctrl: FakeController) -> None:
    """Без CONTROL_TOKEN сайт не должен уметь ни смотреть, ни переключать эфир."""
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:ABC")
    monkeypatch.setenv("CONTROL_URL", "http://worker.test")
    monkeypatch.setenv("CONTROL_TOKEN", "")
    import bot.webhook_app as wh

    monkeypatch.setattr(wh, "make_controller", lambda cfg: ctrl)
    c = TestClient(create_webhook_app(BotConfig()))
    assert c.get("/api/status", headers=auth()).status_code == 503
    assert c.get("/api/metrics", headers=auth()).status_code == 503
    assert c.post("/api/station", json={"target": "a", "station_id": "rp_main"}, headers=auth()).status_code == 503


def test_worker_error_becomes_502(monkeypatch, ctrl: FakeController) -> None:
    class Broken(FakeController):
        async def status(self) -> dict[str, Any]:
            raise ControllerError("воркер недоступен")

    broken = Broken()
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:ABC")
    monkeypatch.setenv("CONTROL_URL", "http://worker.test")
    monkeypatch.setenv("CONTROL_TOKEN", TOKEN)
    import bot.webhook_app as wh

    monkeypatch.setattr(wh, "make_controller", lambda cfg: broken)
    c = TestClient(create_webhook_app(BotConfig()))
    resp = c.get("/api/status", headers=auth())
    assert resp.status_code == 502
    assert "воркер" in resp.json()["detail"]
