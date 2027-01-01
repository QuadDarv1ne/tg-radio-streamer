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

    async def get_settings(self) -> dict[str, Any]:
        self.calls.append(("get_settings", ()))
        return {"audio_aac_bitrate": "192k", "audio_loudnorm": True}

    async def update_settings(
        self,
        *,
        audio_aac_bitrate: str | None = None,
        audio_loudnorm: bool | None = None,
        apply_to_streams: bool = False,
    ) -> dict[str, Any]:
        self.calls.append(("update_settings", (audio_aac_bitrate, audio_loudnorm, apply_to_streams)))
        return {"ok": True, "source": "https://example.test/stream", "targets": []}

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


# ---------- новые маршруты: плейлисты, настройки, now_playing ----------


class PlaylistCtrl(FakeController):
    """Контроллер с плейлистами и статусом playlist-источника."""

    def __init__(self) -> None:
        super().__init__()
        self._pls = [
            {"id": "piano", "title": "Спокойное фортепиано", "tracks": ["a.mp3", "b.mp3", "c.mp3", "d.mp3"]},
            {"id": "ambient", "title": "Эмбиент", "tracks": ["x.mp3"]},
        ]
        self.source_now = "playlist:piano"  # стартовое состояние — играет плейлист

    async def playlists(self) -> list[dict[str, Any]]:
        return [dict(p) for p in self._pls]

    async def playlist_cover(self, playlist_id: str) -> bytes:
        self.calls.append(("playlist_cover", (playlist_id,)))
        if playlist_id == "piano":
            return b"\xff\xd8\xff\xe0JPEGDATA"  # JPEG magic
        raise ControllerError("обложка плейлиста не найдена")

    async def set_source(self, url: str) -> dict[str, Any]:
        self.calls.append(("set_source", (url,)))
        self.source_now = url
        return {
            "ok": True,
            "source": url,
            "source_kind": "playlist",
            "playlist_title": "Спокойное фортепиано",
            "targets": [],
        }

    async def status(self) -> dict[str, Any]:
        st = await super().status()
        st["source"] = self.source_now
        st["source_kind"] = "playlist" if self.source_now.startswith("playlist:") else "radio"
        if st["source_kind"] == "playlist":
            st["playlist_title"] = "Спокойное фортепиано"
        return st


def test_status_now_playing_station(client: TestClient) -> None:
    resp = client.get("/api/status", headers=auth())
    assert resp.status_code == 200
    np = resp.json()["now_playing"]
    assert np["kind"] == "radio"
    assert np["title"]  # для известного источника — название станции


def test_status_now_playing_playlist(monkeypatch) -> None:
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:ABC")
    monkeypatch.setenv("CONTROL_URL", "http://worker.test")
    monkeypatch.setenv("CONTROL_TOKEN", TOKEN)
    import bot.webhook_app as wh

    monkeypatch.setattr(wh, "make_controller", lambda cfg: PlaylistCtrl())
    c = TestClient(create_webhook_app(BotConfig()))
    resp = c.get("/api/status", headers=auth())
    np = resp.json()["now_playing"]
    assert np["kind"] == "playlist"
    assert np["title"] == "Спокойное фортепиано"


def test_playlists_endpoint_lists_and_marks_current(monkeypatch) -> None:
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:ABC")
    monkeypatch.setenv("CONTROL_URL", "http://worker.test")
    monkeypatch.setenv("CONTROL_TOKEN", TOKEN)
    import bot.webhook_app as wh

    monkeypatch.setattr(wh, "make_controller", lambda cfg: PlaylistCtrl())
    c = TestClient(create_webhook_app(BotConfig()))
    resp = c.get("/api/playlists", headers=auth())
    assert resp.status_code == 200
    data = resp.json()
    assert data["ok"] is True
    assert [p["id"] for p in data["playlists"]] == ["piano", "ambient"]
    assert data["current"] == "playlist:piano"
    assert data["now_playing"]["kind"] == "playlist"


def test_set_playlist_switches_source(monkeypatch) -> None:
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:ABC")
    monkeypatch.setenv("CONTROL_URL", "http://worker.test")
    monkeypatch.setenv("CONTROL_TOKEN", TOKEN)
    import bot.webhook_app as wh

    plc = PlaylistCtrl()
    monkeypatch.setattr(wh, "make_controller", lambda cfg: plc)
    c = TestClient(create_webhook_app(BotConfig()))
    resp = c.post("/api/playlist", json={"playlist_id": "piano"}, headers=auth())
    assert resp.status_code == 200
    assert resp.json()["ok"] is True
    call = next(x for x in plc.calls if x[0] == "set_source")
    assert call[1] == ("playlist:piano",)


def test_set_playlist_rejects_bad_id(client: TestClient) -> None:
    resp = client.post("/api/playlist", json={"playlist_id": "../evil"}, headers=auth())
    assert resp.status_code == 400


def test_playlist_cover_returns_image(monkeypatch) -> None:
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:ABC")
    monkeypatch.setenv("CONTROL_URL", "http://worker.test")
    monkeypatch.setenv("CONTROL_TOKEN", TOKEN)
    import bot.webhook_app as wh

    monkeypatch.setattr(wh, "make_controller", lambda cfg: PlaylistCtrl())
    c = TestClient(create_webhook_app(BotConfig()))
    resp = c.get("/api/playlist/cover", params={"playlist_id": "piano"}, headers=auth())
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("image/jpeg")
    assert resp.content == b"\xff\xd8\xff\xe0JPEGDATA"
    assert "max-age" in resp.headers.get("cache-control", "")


def test_playlist_cover_missing_is_404(monkeypatch) -> None:
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:ABC")
    monkeypatch.setenv("CONTROL_URL", "http://worker.test")
    monkeypatch.setenv("CONTROL_TOKEN", TOKEN)
    import bot.webhook_app as wh

    monkeypatch.setattr(wh, "make_controller", lambda cfg: PlaylistCtrl())
    c = TestClient(create_webhook_app(BotConfig()))
    resp = c.get("/api/playlist/cover", params={"playlist_id": "ambient"}, headers=auth())
    assert resp.status_code == 404


def test_playlist_cover_rejects_bad_id(client: TestClient) -> None:
    # заглавные буквы и path traversal — 400 (id сверяется с PLAYLIST_RE воркера);
    # пустой и слишком длинный — 422 (отбиваются Query min/max_length раньше)
    for bad in ("Piano", "../evil"):
        resp = client.get("/api/playlist/cover", params={"playlist_id": bad}, headers=auth())
        assert resp.status_code == 400, bad
    for bad in ("", "a" * 65):
        resp = client.get("/api/playlist/cover", params={"playlist_id": bad}, headers=auth())
        assert resp.status_code == 422, bad


def test_playlist_cover_requires_token(monkeypatch) -> None:
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:ABC")
    monkeypatch.setenv("CONTROL_URL", "http://worker.test")
    monkeypatch.setenv("CONTROL_TOKEN", TOKEN)
    import bot.webhook_app as wh

    monkeypatch.setattr(wh, "make_controller", lambda cfg: PlaylistCtrl())
    c = TestClient(create_webhook_app(BotConfig()))
    resp = c.get("/api/playlist/cover", params={"playlist_id": "piano"})
    assert resp.status_code == 401


def test_settings_get_and_put(client: TestClient, ctrl: FakeController) -> None:
    resp = client.get("/api/settings", headers=auth())
    assert resp.status_code == 200
    assert resp.json()["settings"]["audio_aac_bitrate"] == "192k"

    resp = client.put(
        "/api/settings",
        json={"audio_aac_bitrate": "256k", "audio_loudnorm": False, "apply_to_streams": True},
        headers=auth(),
    )
    assert resp.status_code == 200
    call = next(c for c in ctrl.calls if c[0] == "update_settings")
    assert call[1] == ("256k", False, True)


def test_settings_requires_token(client: TestClient) -> None:
    assert client.get("/api/settings").status_code == 401
    assert client.put("/api/settings", json={"audio_loudnorm": False}).status_code == 401
