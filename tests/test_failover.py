"""Failover источника: probe умер → уход на резерв; primary вернулся → возврат."""

from __future__ import annotations

import asyncio

import pytest
import streamer.worker as worker_mod
from streamer.config import WorkerConfig
from streamer.worker import StreamerWorker


def _make_worker(tmp_path, monkeypatch: pytest.MonkeyPatch, **cfgkw) -> StreamerWorker:
    # conftest обнуляет токены, но .env воркера может задавать интервалы — фиксируем
    monkeypatch.setenv("FAILOVER_PROBE_INTERVAL", str(cfgkw.pop("failover_probe_interval", 3600)))
    monkeypatch.setenv("FAILOVER_RETURN_SUCCESSES", str(cfgkw.pop("failover_return_successes", 2)))
    monkeypatch.delenv("RADIO_URL", raising=False)
    cfg = WorkerConfig(data_dir=str(tmp_path / "data"), **cfgkw)
    monkeypatch.setattr(worker_mod, "Notifier", lambda *_a, **_k: _SilentNotifier())
    return StreamerWorker(cfg)


class _SilentNotifier:
    def notify(self, *key: object, **kw: object) -> None:
        if not hasattr(self, "sent"):
            self.sent: list[tuple[object, ...]] = []
        self.sent.append(key)


def test_failover_disabled_when_interval_zero(tmp_path, monkeypatch):
    w = _make_worker(tmp_path, monkeypatch, failover_probe_interval=0)
    assert asyncio.run(w._failover_tick()) is None  # tick не должен упасть


def test_failover_status_shape(tmp_path, monkeypatch):
    w = _make_worker(tmp_path, monkeypatch)
    st = w.status()
    assert st["failover"]["enabled"] is True
    assert st["failover"]["active"] is False
    assert st["failover"]["primary"].endswith("…") or "/" in st["failover"]["primary"]


def test_failover_primary_dead_switches_to_fallback(tmp_path, monkeypatch):
    w = _make_worker(tmp_path, monkeypatch)
    w.source = "https://dead.example.com/stream"
    w._failover_primary = w.source

    def fake_probe(url, *, timeout=8.0):
        if url == w.source:
            return False, "timed out"
        return True, "audio"

    monkeypatch.setattr(worker_mod, "probe_radio_url", fake_probe)

    async def _no_sync(self, *, force: bool = False):
        return None

    monkeypatch.setattr(StreamerWorker, "_sync_enabled_streams", _no_sync)
    monkeypatch.setattr(
        worker_mod,
        "effective_catalog_stations",
        lambda *, data_dir: (_StubStation("alt", "https://alt.example.com/stream"),),
    )

    asyncio.run(w._failover_tick())

    assert w.source == "https://alt.example.com/stream"
    assert w._failover_url == "https://alt.example.com/stream"
    assert w._failover_primary == "https://dead.example.com/stream"
    assert w.status()["failover"]["active"] is True


def test_failover_returns_after_streak(tmp_path, monkeypatch):
    w = _make_worker(tmp_path, monkeypatch, failover_return_successes=2)
    w.source = "https://alt.example.com/stream"
    w._failover_primary = "https://main.example.com/stream"
    w._failover_url = "https://alt.example.com/stream"

    def fake_probe(url, *, timeout=8.0):
        return (True, "audio")  # primary ожил

    monkeypatch.setattr(worker_mod, "probe_radio_url", fake_probe)

    async def _no_sync(self, *, force: bool = False):
        return None

    monkeypatch.setattr(StreamerWorker, "_sync_enabled_streams", _no_sync)
    # первый успех: streak=1, ещё на резерве
    asyncio.run(w._failover_tick())
    assert w.source == "https://alt.example.com/stream"
    # второй успех: возврат на primary
    asyncio.run(w._failover_tick())
    assert w.source == "https://main.example.com/stream"
    assert w._failover_url == ""
    assert w.status()["failover"]["active"] is False


def test_failover_primary_still_dead_keeps_fallback(tmp_path, monkeypatch):
    w = _make_worker(tmp_path, monkeypatch, failover_return_successes=2)
    w.source = "https://alt.example.com/stream"
    w._failover_primary = "https://main.example.com/stream"
    w._failover_url = "https://alt.example.com/stream"

    def fake_probe(url, *, timeout=8.0):
        return (False, "timed out")  # primary не вернулся

    monkeypatch.setattr(worker_mod, "probe_radio_url", fake_probe)
    asyncio.run(w._failover_tick())
    assert w.source == "https://alt.example.com/stream"
    assert w._failover_ok_streak == 0


def test_set_source_resets_failover(tmp_path, monkeypatch):
    w = _make_worker(tmp_path, monkeypatch)
    w._failover_url = "https://alt.example.com/stream"
    w._failover_primary = "https://old.example.com/stream"

    def fake_probe(url, *, timeout=12.0):
        return True, "audio"

    monkeypatch.setattr(worker_mod, "probe_radio_url", fake_probe)

    async def _no_sync(self, *, force: bool = False):
        return None

    monkeypatch.setattr(StreamerWorker, "_sync_enabled_streams", _no_sync)
    asyncio.run(w.set_source("https://new.example.com/stream"))
    assert w._failover_primary == "https://new.example.com/stream"
    assert w._failover_url == ""
    assert w._failover_ok_streak == 0


def test_no_fallback_found_keeps_current(tmp_path, monkeypatch):
    w = _make_worker(tmp_path, monkeypatch)
    w.source = "https://dead.example.com/stream"
    w._failover_primary = w.source

    def fake_probe(url, *, timeout=8.0):
        return False, "timed out"  # всё умерло

    monkeypatch.setattr(worker_mod, "probe_radio_url", fake_probe)
    monkeypatch.setattr(
        worker_mod,
        "effective_catalog_stations",
        lambda *, data_dir: (_StubStation("alt", "https://alt.example.com/s"),),
    )
    asyncio.run(w._failover_tick())
    # источник не сменился: живого резерва нет
    assert w.source == "https://dead.example.com/stream"
    assert w._failover_url == ""


class _StubStation:
    def __init__(self, id: str, url: str) -> None:
        self.id = id
        self.url = url
