"""Избранные радиостанции: хранилище воркера, API, клавиатуры и кнопки бота."""

from __future__ import annotations

import json
from unittest.mock import MagicMock

from bot.callback_commands import handle_callback
from bot.control_sync import SyncRemoteController
from bot.favorites_kb import favorites_empty_keyboard, favorites_keyboard
from bot.keyboards import stations_keyboard
from bot.stations import STATION_BY_ID
from fastapi.testclient import TestClient
from streamer.config import WorkerConfig
from streamer.favorites import favorites_path, load_favorites, save_favorites, toggle_favorite
from streamer.worker import StreamerWorker


def _worker(tmp_path) -> StreamerWorker:
    cfg = WorkerConfig()
    cfg.data_dir = str(tmp_path)
    cfg.control_token = ""
    return StreamerWorker(cfg)


def test_load_favorites_missing_file(tmp_path) -> None:
    assert load_favorites(str(tmp_path)) == []


def test_save_and_load_roundtrip(tmp_path) -> None:
    ids = save_favorites(str(tmp_path), ["evropa_plus", "rp_main", "rp_main", "bogus_id"])
    assert ids == ["rp_main", "evropa_plus"]  # порядок каталога, дубли и мусор отброшены
    assert load_favorites(str(tmp_path)) == ["rp_main", "evropa_plus"]
    with open(favorites_path(str(tmp_path)), encoding="utf-8") as fh:
        data = json.load(fh)
    assert data == ["rp_main", "evropa_plus"]


def test_toggle_favorite(tmp_path) -> None:
    ids, added = toggle_favorite(str(tmp_path), "rp_main")
    assert added and ids == ["rp_main"]
    ids, added = toggle_favorite(str(tmp_path), "rp_main")
    assert not added and ids == []


def test_api_favorites_endpoints(tmp_path) -> None:
    worker = _worker(tmp_path)
    client = TestClient(worker.build_api())

    resp = client.get("/favorites")
    assert resp.status_code == 200
    assert resp.json() == {"ok": True, "favorites": []}

    resp = client.post("/favorites/toggle", json={"id": "rp_main"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["added"] is True
    assert body["favorites"] == ["rp_main"]

    resp = client.put("/favorites", json={"ids": ["zametki_nope"]})
    assert resp.status_code == 400

    resp = client.put("/favorites", json={"ids": ["chanson", "dfm"]})
    assert resp.status_code == 200
    assert resp.json()["favorites"] == ["chanson", "dfm"]

    resp = client.get("/favorites")
    assert resp.json()["favorites"] == ["chanson", "dfm"]


def test_api_favorites_requires_token(tmp_path) -> None:
    cfg = WorkerConfig()
    cfg.data_dir = str(tmp_path)
    cfg.control_token = "secret"
    client = TestClient(StreamerWorker(cfg).build_api())
    assert client.get("/favorites").status_code == 401
    assert client.post("/favorites/toggle", json={"id": "rp_main"}).status_code == 401


def test_stations_keyboard_with_favorites() -> None:
    kb = stations_keyboard(page=0, current_source="", favorites={"evropa_plus"})
    rows = kb["inline_keyboard"]
    # избранные вверху: первая строка — Европа Плюс со звездой
    first_station_row = rows[0]
    texts = [b["text"] for b in first_station_row]
    assert any("Европа" in t for t in texts), texts
    assert "★" in texts
    datas = [b["callback_data"] for b in first_station_row]
    assert "r:f:evropa_plus" in datas


def test_favorites_keyboard_renders() -> None:
    kb = favorites_keyboard(["rp_main", "chanson"])
    datas = [b["callback_data"] for row in kb["inline_keyboard"] for b in row]
    assert "r:f:rp_main" in datas
    assert "r:f:chanson" in datas
    assert "rad" in datas  # кнопка добавления
    empty = favorites_empty_keyboard()
    assert any(b["callback_data"] == "rad" for row in empty["inline_keyboard"] for b in row)


def test_callback_toggle_and_view_favorites() -> None:
    ctrl = MagicMock(spec=SyncRemoteController)
    ctrl.status.return_value = {
        "source": STATION_BY_ID["rp_main"].url,
        "video_mode": "image",
        "worker_uptime": 1,
        "targets": [],
    }
    ctrl.favorites.return_value = []
    ctrl.toggle_favorite.return_value = {"ok": True, "added": True, "favorites": ["rp_main"]}

    reply = handle_callback("r:f:rp_main", ctrl)
    ctrl.toggle_favorite.assert_called_once_with("rp_main")
    # после переключения показывается обновлённый список станций
    assert "Радиостанции" in reply.text
    datas = [b["callback_data"] for row in reply.reply_markup["inline_keyboard"] for b in row]
    assert "r:f:rp_main" in datas

    ctrl.favorites.return_value = ["rp_main"]
    reply = handle_callback("r:fv", ctrl)
    assert "Избранные станции" in reply.text
    datas = [b["callback_data"] for row in reply.reply_markup["inline_keyboard"] for b in row]
    assert "r:f:rp_main" in datas


def test_callback_favorites_empty_screen() -> None:
    ctrl = MagicMock(spec=SyncRemoteController)
    ctrl.status.return_value = {"source": "", "video_mode": "none", "worker_uptime": 0, "targets": []}
    ctrl.favorites.return_value = []
    reply = handle_callback("r:fv", ctrl)
    assert "Избранных пока нет" in reply.text
