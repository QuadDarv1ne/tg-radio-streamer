"""Prometheus /metrics воркера."""

from __future__ import annotations

from fastapi.testclient import TestClient
from streamer.config import WorkerConfig
from streamer.metrics import render_prometheus
from streamer.worker import StreamerWorker


def test_render_prometheus_contains_gauges() -> None:
    text = render_prometheus(
        {
            "worker_uptime": 120,
            "video_encoder": "h264_amf",
            "targets": [
                {"name": "tg", "running": True, "enabled": True, "restarts": 2, "uptime": 60},
            ],
        }
    )
    assert "tg_radio_running_streams 1" in text
    assert 'tg_radio_target_running{name="tg"} 1' in text
    assert "tg_radio_target_restarts_total" in text
    assert 'tg_radio_worker_info{video_encoder="h264_amf"} 1' in text


def test_render_prometheus_default_encoder_without_status_field() -> None:
    text = render_prometheus({"worker_uptime": 1, "targets": []})
    assert 'tg_radio_worker_info{video_encoder="libx264"} 1' in text


def test_render_prometheus_last_spawn_ago() -> None:
    """Новая метрика: возраст последней попытки запуска цели (-1 = ещё не пытались)."""
    text = render_prometheus(
        {
            "worker_uptime": 10,
            "targets": [
                {"name": "tg", "running": False, "enabled": True, "last_spawn_ago": 37},
                {"name": "vk", "running": False, "enabled": False, "last_spawn_ago": -1},
            ],
        }
    )
    assert 'tg_radio_target_last_spawn_ago_seconds{name="tg"} 37' in text
    assert 'tg_radio_target_last_spawn_ago_seconds{name="vk"} -1' in text


def test_metrics_endpoint(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("CONTROL_TOKEN", raising=False)
    cfg = WorkerConfig()
    cfg.data_dir = str(tmp_path)
    cfg.control_token = ""
    worker = StreamerWorker(cfg)
    client = TestClient(worker.build_api())
    resp = client.get("/metrics")
    assert resp.status_code == 200
    assert "tg_radio_worker_uptime_seconds" in resp.text
    assert "text/plain" in resp.headers.get("content-type", "")
