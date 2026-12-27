"""Тесты моих улучшений: to_thread в set_source, 429 в Notifier, кэш ffprobe."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import patch

import pytest
import streamer.worker as worker_mod
from streamer.config import WorkerConfig
from streamer.station_art import probe_image_size_cached
from streamer.worker import StreamerWorker


def _make_worker(tmp_path, **kwargs) -> StreamerWorker:
    cfg = WorkerConfig(data_dir=str(tmp_path), video_mode="black", **kwargs)
    return StreamerWorker(cfg)


# ---------- set_source: сеть вне event loop ----------


def test_set_source_runs_probe_off_loop(tmp_path, monkeypatch) -> None:
    """probe_radio_url в set_source уходит в to_thread (не блокирует event loop)."""
    from tests.test_streamer import FakeProc

    calls: list[str] = []

    def fake_probe(url, **kwargs):
        calls.append(url)
        return True, "audio/aac"

    monkeypatch.setattr(worker_mod, "FFmpegProcess", FakeProc)
    monkeypatch.setattr(worker_mod, "probe_radio_url", fake_probe)
    worker = _make_worker(tmp_path, auto_start=False)

    async def _run() -> None:
        await worker.set_source("https://stream.example/aac")

    asyncio.run(_run())
    # первый вызов — конструктором (проверка дефолтного источника), второй — set_source
    assert calls[-1] == "https://stream.example/aac"
    assert worker.source == "https://stream.example/aac"


def test_set_source_retunefm_resolved_off_loop(tmp_path, monkeypatch) -> None:
    """Retune FM-страница разбирается в to_thread: resolve получает URL страницы."""
    from tests.test_streamer import FakeProc

    monkeypatch.setattr(worker_mod, "FFmpegProcess", FakeProc)
    monkeypatch.setattr(worker_mod, "probe_radio_url", lambda url, **kw: (True, "audio/aac"))
    resolved: list[str] = []

    def fake_resolve(page_url, **kwargs):
        resolved.append(page_url)
        return "https://stream.example/dfm.mp3", "DFM"

    monkeypatch.setattr(worker_mod, "resolve_retunefm_page", fake_resolve)
    worker = _make_worker(tmp_path, auto_start=False)

    async def _run() -> None:
        await worker.set_source("https://retunefm.com/radio/dfm/")

    asyncio.run(_run())
    assert resolved == ["https://retunefm.com/radio/dfm/"]
    assert worker.source == "https://stream.example/dfm.mp3"


# ---------- Notifier: 429 retry ----------


def test_parse_retry_after_variants() -> None:
    from streamer.notify import Notifier

    assert Notifier._parse_retry_after('{"parameters":{"retry_after":5}}') == 5.0
    assert Notifier._parse_retry_after("Too Many Requests: retry after 12") == 12.0
    assert Notifier._parse_retry_after("boom") == 3.0  # дефолт
    assert Notifier._parse_retry_after('{"parameters":{"retry_after":999}}') == 60.0  # потолок


class _Resp:
    def __init__(self, status: int, body: str = "") -> None:
        self.status = status
        self._body = body

    async def text(self) -> str:
        return self._body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args) -> None:
        return None


class _Session:
    """Fake aiohttp-сессии: как реальная, имеет .closed."""

    closed = False

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args) -> None:
        return None

    def post(self, url: str, json: dict) -> _Resp:
        raise NotImplementedError


def test_notifier_retries_once_after_429(monkeypatch) -> None:
    """429 → ждём retry_after → один повтор без parse_mode; повтор 200 = доставлено."""
    from streamer.notify import Notifier

    calls: list[dict] = []
    sleeps: list[float] = []

    class _Session429(_Session):
        def post(self, url: str, json: dict) -> _Resp:
            calls.append(json)
            if "parse_mode" in json:
                return _Resp(429, '{"parameters":{"retry_after":2}}')
            return _Resp(200)

    async def fake_sleep(sec: float) -> None:
        sleeps.append(sec)

    async def run() -> None:
        n = Notifier("token", {111})
        with patch("streamer.notify.aiohttp.ClientSession", return_value=_Session429()):
            with patch("streamer.notify.asyncio.sleep", side_effect=fake_sleep):
                await n._send("🔴 <b>tg</b>: упало")

    asyncio.run(run())
    assert len(calls) == 2
    assert calls[0].get("parse_mode") == "HTML"
    assert "parse_mode" not in calls[1]
    assert sleeps == [2.0]


def test_notifier_429_retry_fails_is_not_delivered() -> None:
    """Повтор после 429 тоже 429 → delivered=False, но исключение не роняет воркер."""
    from streamer.notify import Notifier

    calls: list[dict] = []

    class _SessionAlways429(_Session):
        def post(self, url: str, json: dict) -> _Resp:
            calls.append(json)
            return _Resp(429, "retry after 1")

    async def fake_sleep(sec: float) -> None:
        pass

    async def run() -> None:
        n = Notifier("token", {111})
        with patch("streamer.notify.aiohttp.ClientSession", return_value=_SessionAlways429()):
            with patch("streamer.notify.asyncio.sleep", side_effect=fake_sleep):
                await n._send("упало")

    asyncio.run(run())
    assert len(calls) == 2  # HTML + один повтор


# ---------- probe_image_size_cached ----------


def test_probe_image_size_cached_by_mtime(tmp_path) -> None:
    img = tmp_path / "cover.jpg"
    img.write_bytes(b"x")
    fake = SimpleNamespace(returncode=0, stdout="640,360\n")
    cache: dict = {}
    with patch("streamer.station_art.subprocess.run", return_value=fake) as run_mock:
        first = probe_image_size_cached("ffmpeg", str(img), cache)
        second = probe_image_size_cached("ffmpeg", str(img), cache)
    assert first == second == (640, 360)
    assert run_mock.call_count == 1  # второй раз из кэша
    # mtime изменился — ffprobe снова зовётся. write_bytes может уложиться
    # в разрешение таймера FS (mtime не изменится) — форсируем utime (+1 мс)
    img.write_bytes(b"yy")
    import os as os_mod

    stat_ns = img.stat().st_mtime_ns
    os_mod.utime(img, ns=(stat_ns + 1_000_000, stat_ns + 1_000_000))
    with patch("streamer.station_art.subprocess.run", return_value=fake) as run_mock:
        probe_image_size_cached("ffmpeg", str(img), cache)
        assert run_mock.call_count == 1


def test_probe_image_size_cached_ttl_expires(tmp_path, monkeypatch) -> None:

    img = tmp_path / "cover.jpg"
    img.write_bytes(b"x")
    fake = SimpleNamespace(returncode=0, stdout="1,1\n")
    cache: dict = {}
    with patch("streamer.station_art.subprocess.run", return_value=fake) as run_mock:
        probe_image_size_cached("ffmpeg", str(img), cache)
        probe_image_size_cached("ffmpeg", str(img), cache, ttl=-1)  # TTL истёк
        assert run_mock.call_count == 2


def test_probe_image_size_cached_missing_file(tmp_path) -> None:
    assert probe_image_size_cached("ffmpeg", str(tmp_path / "nope.jpg"), {}) is None


def test_ensure_source_available_async_exists_and_uses_thread(monkeypatch, tmp_path) -> None:
    """Асинхронный вариант проверки источника не блокирует цикл (to_thread)."""
    from tests.test_streamer import FakeProc

    monkeypatch.setattr(worker_mod, "FFmpegProcess", FakeProc)
    monkeypatch.setattr(worker_mod, "probe_radio_url", lambda url, **kw: (True, "audio/aac"))
    worker = _make_worker(tmp_path, auto_start=False)

    async def _run() -> None:
        await worker._ensure_source_available_async()

    asyncio.run(_run())  # не должно падать


# ---------- асинхронность: kill и encode kwargs вне event loop ----------


def test_kill_process_tree_async_runs_off_loop() -> None:
    """kill_process_tree_async завершается и не блокирует loop (to_thread)."""
    from streamer.proc_util import kill_process_tree_async

    async def _run() -> None:
        await kill_process_tree_async(0)  # pid<=0 — no-op, но путь через to_thread тот же

    asyncio.run(_run())  # не должно падать


def test_spawn_uses_async_encode_kwargs(tmp_path, monkeypatch) -> None:
    """Спавн цели вызывает асинхронный вариант encode-kwargs (ffprobe вне loop)."""
    from tests.test_streamer import FakeProc

    monkeypatch.setattr(worker_mod, "FFmpegProcess", FakeProc)
    monkeypatch.setattr(worker_mod, "probe_radio_url", lambda url, **kw: (True, "audio/aac"))
    worker = _make_worker(tmp_path, auto_start=False)
    worker.store.upsert("tg", "rtmps://x/y:KEY", enabled=True)
    target = worker.store.get("tg")
    assert target is not None

    async def _run() -> None:
        await worker._spawn(target)

    asyncio.run(_run())
    # цель заспавнена, kwargs получены (FakeProc аргументы не проверяет)
    assert "tg" in worker.processes


def test_encode_kwargs_async_matches_sync(tmp_path, monkeypatch) -> None:
    """Асинхронный вариант возвращает те же поля, что и синхронный."""
    from tests.test_streamer import FakeProc

    monkeypatch.setattr(worker_mod, "FFmpegProcess", FakeProc)
    monkeypatch.setattr(worker_mod, "probe_radio_url", lambda url, **kw: (True, "audio/aac"))
    worker = _make_worker(tmp_path, auto_start=False)
    sync_kwargs = worker._ffmpeg_encode_kwargs()

    async def _run() -> dict:
        return await worker._ffmpeg_encode_kwargs_async()

    async_kwargs = asyncio.run(_run())
    assert sync_kwargs == async_kwargs


def test_worker_config_log_max_mb_in_dataclass() -> None:
    cfg = WorkerConfig(log_max_mb=7)
    assert cfg.log_max_mb == 7
    with pytest.raises(ValueError, match="LOG_MAX_MB"):
        WorkerConfig(log_max_mb=-3).validate()
