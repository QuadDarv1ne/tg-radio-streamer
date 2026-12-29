"""Регрессионные тесты фикса watchdog: зависание release() на живом процессе.

Сценарий: tee потерял slave («continuing with N/M slaves»), ffmpeg при этом ЖИВ
(ffmpeg 6.x продолжает с оставшимися muxer'ами). Старый код звал proc.release()
без stop() — реальный release() делает await proc.wait() на живом процессе и
watchdog-таск зависал навсегда (эфир оставался мёртвым молча). FakeProc из
test_streamer не ловил это: его release() пуст. Здесь заглушка StrictReleaseProc,
чей release() ждёт живой self.proc — как настоящий.
"""

from __future__ import annotations

import asyncio
import os

import streamer.worker as worker_mod
from tests.test_streamer import FakeProc, _make_worker  # type: ignore[attr-defined]


class _FakeLiveProc:
    """Минимальный «живой» процесс: returncode None; terminate() завершает."""

    def __init__(self) -> None:
        self.returncode: int | None = None

    async def wait(self) -> int:
        # живой процесс: wait() не завершается (до фикса release() висел здесь)
        await asyncio.sleep(3600)
        return 0

    def terminate(self) -> None:
        self.returncode = 1  # имитация terminate реального процесса

    def kill(self) -> None:
        self.returncode = 1


class _FakeDeadProc:
    """«Умерший» процесс: returncode задан, wait() возвращается сразу."""

    def __init__(self) -> None:
        self.returncode: int | None = 1

    async def wait(self) -> int:
        return 1

    def terminate(self) -> None:
        pass

    def kill(self) -> None:
        pass


class StrictReleaseProc(FakeProc):
    """FakeProc с честным release(): ждёт живой self.proc (как настоящий FFmpegProcess)."""

    async def stop(self, timeout: float = 8.0) -> None:
        self.stop_requested = True
        self.running = False
        # terminate() реального процесса выставляет returncode — поэтому
        # release() после stop() не ждёт
        if self.proc is not None:
            self.proc.terminate()

    async def release(self) -> None:
        if self.proc is not None and self.proc.returncode is None:
            await self.proc.wait()
        self.cleanup()


def _write_log(proc, text: str) -> None:
    path = proc.log_path
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(text + "\n")
    stat = os.stat(path)
    os.utime(path, ns=(stat.st_mtime_ns + 1_000_000, stat.st_mtime_ns + 1_000_000))


def _fanout_worker(tmp_path, monkeypatch) -> tuple:
    monkeypatch.setattr(worker_mod, "FFmpegProcess", StrictReleaseProc)

    # last_error читает лог-файл (как настоящий FFmpegProcess и как в
    # test_fanout_slave_loss) — иначе детекция «continuing» не сработает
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
        seed_targets="a=rtmps://x/a:K1;b=rtmps://x/b:K2",
        auto_start=False,
        ffmpeg_fanout=True,
    )
    asyncio.run(worker.autostart())
    asyncio.run(worker.start(None))
    proc = worker.processes["a"]
    os.makedirs(os.path.dirname(proc.log_path), exist_ok=True)
    open(proc.log_path, "a", encoding="utf-8").close()
    return worker, proc


def test_watchdog_survives_slave_loss_on_live_process(tmp_path, monkeypatch) -> None:
    """«continuing» при живом ffmpeg: тик watchdog завершается, группа перезапущена.

    До фикса _watchdog_group висел на proc.release() (wait() живого процесса) —
    asyncio.wait_for ловил бы TimeoutError вместо нового процесса.
    """
    worker, proc = _fanout_worker(tmp_path, monkeypatch)
    proc.proc = _FakeLiveProc()  # «живой» процесс

    _write_log(proc, "[tee @ 0x1] Slave muxer #1 failed: Connection timed out, continuing with 1/2 slaves.")
    asyncio.run(asyncio.wait_for(worker._watchdog_tick(), timeout=10))

    second = worker.processes["a"]
    assert second is not proc, "watchdog должен был пересоздать fanout-группу"
    assert second.restarts == 1  # счётчик унаследован


def test_watchdog_restart_on_dead_process_not_broken(tmp_path, monkeypatch) -> None:
    """Обычный путь (процесс умер сам) работает: рестарт, счётчик растёт, без зависаний."""
    worker, proc = _fanout_worker(tmp_path, monkeypatch)
    proc.running = False  # процесс завершился (FakeProc.is_running → False)
    proc.proc = _FakeDeadProc()

    asyncio.run(asyncio.wait_for(worker._watchdog_tick(), timeout=10))
    second = worker.processes["a"]
    assert second is not proc
    assert second.restarts == 1
