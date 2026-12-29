"""Детекция потери slave в fanout: ffmpeg 6.x пишет «continuing with N/M slaves»
и живёт дальше — watchdog должен форсировать рестарт группы."""

from __future__ import annotations

import asyncio
import os

import streamer.worker as worker_mod
from tests.test_streamer import FakeProc, _make_worker  # type: ignore[attr-defined]


def _write_log(proc: FakeProc, text: str) -> None:
    """FakeProc.last_error — property без сеттера: пишем в лог-файл."""
    path = proc.log_path
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(text + "\n")
    stat = os.stat(path)
    os.utime(path, ns=(stat.st_mtime_ns + 1_000_000, stat.st_mtime_ns + 1_000_000))


def _fanout_worker(tmp_path, monkeypatch) -> tuple:
    monkeypatch.setattr(worker_mod, "FFmpegProcess", FakeProc)

    # FakeProc.last_error — property, читающая лог-файл (как настоящий FFmpegProcess)
    def _fake_last_error(self) -> str:
        try:
            with open(self.log_path, encoding="utf-8", errors="replace") as fh:
                lines = [ln.strip() for ln in fh.read().splitlines() if ln.strip()]
            return lines[-1] if lines else ""
        except OSError:
            return ""

    FakeProc.last_error = property(_fake_last_error)
    worker = _make_worker(
        tmp_path,
        seed_targets="a=rtmps://x/a:K1;b=rtmps://x/b:K2",  # разделитель целей — ";"
        auto_start=False,
        ffmpeg_fanout=True,
    )
    asyncio.run(worker.autostart())
    asyncio.run(worker.start(None))
    proc = worker.processes["a"]
    # у FakeProc spawn не создаёт лог — создадим пустой (папка logs есть, файл нет)
    os.makedirs(os.path.dirname(proc.log_path), exist_ok=True)
    open(proc.log_path, "a", encoding="utf-8").close()
    return worker, proc


def test_fanout_restarts_on_slave_continuing(tmp_path, monkeypatch) -> None:
    """«Slave muxer ... continuing with 1/2 slaves» в last_error -> рестарт группы."""
    worker, proc = _fanout_worker(tmp_path, monkeypatch)
    assert worker.processes["b"] is proc  # fanout: один процесс на группу

    _write_log(proc, "[tee @ 0x1] Slave muxer #1 failed: Connection timed out, continuing with 1/2 slaves.")
    asyncio.run(worker._watchdog_tick())

    second = worker.processes["a"]
    assert second is not proc, "watchdog должен был пересоздать fanout-группу"
    assert second.restarts == 1


def test_fanout_no_restart_without_slave_loss(tmp_path, monkeypatch) -> None:
    """Обычный шум/ошибка в last_error (не «continuing») — группу не трогаем."""
    worker, proc = _fanout_worker(tmp_path, monkeypatch)

    _write_log(proc, "[tcp @ 0x1] Connection timed out")
    asyncio.run(worker._watchdog_tick())
    assert worker.processes["a"] is proc

    _write_log(proc, "frame= 100 fps= 30 q=-1.0 size= 256 time=00:00:10 bitrate=800k")
    asyncio.run(worker._watchdog_tick())
    assert worker.processes["a"] is proc


def test_fanout_slave_loss_message_sent(tmp_path, monkeypatch) -> None:
    """При потере slave шлётся уведомление и запись в журнал событий."""
    worker, proc = _fanout_worker(tmp_path, monkeypatch)

    sent: list[str] = []
    monkeypatch.setattr(worker.notifier, "notify", lambda key, text: sent.append(text))

    _write_log(proc, "[tee @ 0x1] Slave muxer #0 failed: Input/output error, continuing with 1/2 slaves.")
    asyncio.run(worker._watchdog_tick())

    events = [e["kind"] for e in worker.events_snapshot(10)]
    assert "stream_down" in events
    assert sent, "должно прийти уведомление о падении"
