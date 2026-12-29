"""POST /reload и перечитывание targets.json."""

from __future__ import annotations

import asyncio

import streamer.worker as worker_mod
from fastapi.testclient import TestClient
from streamer.config import WorkerConfig
from streamer.worker import StreamerWorker
from tests.test_streamer import FakeProc


def test_reload_picks_up_edited_targets(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("CONTROL_TOKEN", raising=False)
    monkeypatch.setattr(worker_mod, "FFmpegProcess", FakeProc)
    path = tmp_path / "targets.json"
    path.write_text(
        '{"tg": {"url": "rtmps://x/a", "enabled": true}}',
        encoding="utf-8",
    )

    async def _run() -> None:
        cfg = WorkerConfig()
        cfg.data_dir = str(tmp_path)
        cfg.control_token = ""
        worker = StreamerWorker(cfg)
        path.write_text(
            '{"tg": {"url": "rtmps://x/a", "enabled": false}, "vk": {"url": "rtmp://y", "enabled": true}}',
            encoding="utf-8",
        )
        st = await worker.reload_from_disk()
        assert len(st["targets"]) == 2
        by_name = {t["name"]: t for t in st["targets"]}
        assert by_name["tg"]["enabled"] is False
        assert by_name["vk"]["enabled"] is True

    asyncio.run(_run())


def test_reload_api_endpoint(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("CONTROL_TOKEN", raising=False)
    (tmp_path / "targets.json").write_text("{}", encoding="utf-8")
    cfg = WorkerConfig()
    cfg.data_dir = str(tmp_path)
    cfg.control_token = ""
    client = TestClient(StreamerWorker(cfg).build_api())
    resp = client.post("/reload")
    assert resp.status_code == 200
    assert resp.json().get("ok") is True
