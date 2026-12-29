from __future__ import annotations

from unittest.mock import AsyncMock

from fastapi.testclient import TestClient
from streamer.config import WorkerConfig
from streamer.worker import StreamerWorker


def test_stations_health_endpoint(tmp_path) -> None:
    cfg = WorkerConfig()
    cfg.data_dir = str(tmp_path)
    cfg.control_token = ""
    worker = StreamerWorker(cfg)
    client = TestClient(worker.build_api())
    resp = client.get("/stations/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["ok"] is True
    assert isinstance(data.get("health"), dict)


def test_stations_probe_endpoint(tmp_path, monkeypatch) -> None:
    cfg = WorkerConfig()
    cfg.data_dir = str(tmp_path)
    cfg.control_token = ""
    worker = StreamerWorker(cfg)
    fake = {"ok": True, "failures": 0, "stations": [], "health": {}}
    mock_probe = AsyncMock(return_value=fake)
    monkeypatch.setattr(worker, "probe_stations_catalog", mock_probe)
    client = TestClient(worker.build_api())
    resp = client.post("/stations/probe")
    assert resp.status_code == 200
    assert resp.json()["ok"] is True
    mock_probe.assert_awaited_once()
