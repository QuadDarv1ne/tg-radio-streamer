"""Memory-guard watchdog: ffmpeg с разросшимся RSS (буферизация tee в отвалившийся
RTMP-эфир, сокет CLOSE-WAIT) принудительно перезапускается до OOM."""

from __future__ import annotations

import asyncio
import os

from streamer.worker import FFmpegProcess
from tests.test_fanout_slave_loss import _fanout_worker  # type: ignore[attr-defined]
from tests.test_streamer import FakeProc  # type: ignore[attr-defined]


def test_watchdog_forces_restart_on_high_rss(tmp_path, monkeypatch) -> None:
    """RSS выше потолка -> группа перезапускается, рестарты наследуются."""
    worker, proc = _fanout_worker(tmp_path, monkeypatch)
    assert worker.processes["b"] is proc

    monkeypatch.setattr(FakeProc, "memory_mb", lambda self: 812.3)
    asyncio.run(worker._watchdog_tick())

    second = worker.processes["a"]
    assert second is not proc, "watchdog должен был пересоздать fanout-группу"
    assert second.restarts == 1
    events = [e["kind"] for e in worker.events_snapshot(10)]
    assert "stream_restart_forced" in events


def test_watchdog_no_restart_below_rss(tmp_path, monkeypatch) -> None:
    """RSS в норме — группу не трогаем."""
    worker, proc = _fanout_worker(tmp_path, monkeypatch)

    monkeypatch.setattr(FakeProc, "memory_mb", lambda self: 210.0)
    asyncio.run(worker._watchdog_tick())
    assert worker.processes["a"] is proc


def test_watchdog_memory_guard_disabled(tmp_path, monkeypatch) -> None:
    """FFMPEG_MAX_RSS_MB=0 — проверка выключена, даже большой RSS не рестартит."""
    worker, proc = _fanout_worker(tmp_path, monkeypatch)
    worker.cfg.ffmpeg_max_rss_mb = 0

    monkeypatch.setattr(FakeProc, "memory_mb", lambda self: 5000.0)
    asyncio.run(worker._watchdog_tick())
    assert worker.processes["a"] is proc


def test_watchdog_memory_none_no_restart(tmp_path, monkeypatch) -> None:
    """memory_mb() == None (не Linux / процесс мёртв) — группу не трогаем."""
    worker, proc = _fanout_worker(tmp_path, monkeypatch)

    monkeypatch.setattr(FakeProc, "memory_mb", lambda self: None)
    asyncio.run(worker._watchdog_tick())
    assert worker.processes["a"] is proc


def test_ffmpeg_process_memory_mb_parses_statm() -> None:
    """Настоящий FFmpegProcess.memory_mb читает /proc/<pid>/statm (Linux)."""
    if not os.path.exists("/proc/self/statm"):
        return  # не Linux — метод возвращает None, проверять нечего

    class _StubProc:
        pid = os.getpid()

    fp = FFmpegProcess("t", [], os.path.join("/tmp", "t.log"))
    fp.proc = _StubProc()  # type: ignore[assignment]
    rss = fp.memory_mb()
    assert rss is not None and rss > 0, "process itself must have resident memory"


def test_ffmpeg_process_memory_mb_missing_proc() -> None:
    """Нет proc / нет /proc-записи -> None (не падаем)."""
    fp = FFmpegProcess("t", [], os.path.join("/tmp", "t.log"))
    assert fp.memory_mb() is None  # proc is None

    class _StubProc:
        pid = 2**31 - 1  # заведомо несуществующий

    fp.proc = _StubProc()  # type: ignore[assignment]
    assert fp.memory_mb() is None
