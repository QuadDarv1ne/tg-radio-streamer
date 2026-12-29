"""WATCH_DATA_FILES — автоперечитывание data/."""

from __future__ import annotations

import asyncio

import streamer.worker as worker_mod
from streamer.config import WorkerConfig
from streamer.worker import StreamerWorker
from tests.test_streamer import FakeProc


def test_reload_after_external_targets_edit(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(worker_mod, "FFmpegProcess", FakeProc)
    path = tmp_path / "targets.json"
    path.write_text('{"tg": {"url": "rtmps://x", "enabled": true}}', encoding="utf-8")

    async def _tick() -> None:
        cfg = WorkerConfig()
        cfg.data_dir = str(tmp_path)
        worker = StreamerWorker(cfg)
        path.write_text('{"tg": {"url": "rtmps://x", "enabled": false}}', encoding="utf-8")
        worker._data_mtimes_snapshot = (0.0, None)
        if worker._current_data_mtimes() != worker._data_mtimes_snapshot:
            await worker.reload_from_disk()
        by = {t["name"]: t for t in worker.status()["targets"]}
        assert by["tg"]["enabled"] is False

    asyncio.run(_tick())
