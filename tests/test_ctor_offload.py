"""Тесты: конструктор StreamerWorker не блокирует сеть, точки входа проверяют источник асинхронно."""

from __future__ import annotations

import asyncio

import streamer.worker as worker_mod
from tests.test_improvements import _make_worker


def test_ctor_does_not_probe_network(monkeypatch, tmp_path) -> None:
    """Конструктор не должен звать probe_radio_url — сеть только в async-путях."""
    calls = {"probe": 0}

    def fake_probe(url: str, **kw):
        calls["probe"] += 1
        return True, "audio/aac"

    monkeypatch.setattr(worker_mod, "probe_radio_url", fake_probe)
    worker = _make_worker(tmp_path, auto_start=False)
    assert calls["probe"] == 0
    assert worker.source  # источник загружен из файла/env, без сети


def test_run_worker_probes_source_async(monkeypatch, tmp_path) -> None:
    """run_worker вызывает _ensure_source_available_async до autostart."""
    import inspect

    src = inspect.getsource(worker_mod.run_worker)
    assert "_ensure_source_available_async" in src
    assert "create_task(worker.notifier.probe_admins())" in src
    # и probe_admins больше не блокирует перед autostart
    assert "await worker.notifier.probe_admins()" not in src


def test_run_local_probes_source_async() -> None:
    """run_local: проверка источника асинхронная, probe_admins не перед autostart."""
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    src = (root / "run_local.py").read_text(encoding="utf-8")
    assert "_ensure_source_available_async" in src
    body = src.split("await worker.autostart()")[0]
    assert "await worker.notifier.probe_admins()" not in body


def test_ensure_source_available_async_fallback(monkeypatch, tmp_path) -> None:
    """Недоступный источник переключает воркер на fallback вне event loop."""
    from streamer.config import WorkerConfig

    def fake_probe(url: str, **kw):
        return False, "timeout"

    monkeypatch.setattr(worker_mod, "probe_radio_url", fake_probe)
    cfg = WorkerConfig(data_dir=str(tmp_path), auto_start=False, control_token="", bot_token="", admin_ids=[])
    worker = worker_mod.StreamerWorker(cfg)
    worker.source = "https://broken.example/stream"

    async def _run():
        await worker._ensure_source_available_async()

    asyncio.run(_run())
    assert worker.source != "https://broken.example/stream"  # переключился на fallback
