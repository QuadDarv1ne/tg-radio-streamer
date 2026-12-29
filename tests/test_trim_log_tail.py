"""Семантическая обрезка лога перед новым спавном: ошибки прошлой сессии
не должны переживать рестарт (watchdog детектит «continuing» по свежему
хвосту, /status не должен показывать ошибку умершего процесса)."""

from __future__ import annotations

import asyncio
import os

from streamer import worker as worker_mod
from streamer.log_util import truncate_log_if_large
from streamer.worker import FFmpegProcess, _trim_log_tail


def _fail_exec(*args, **kwargs):
    raise RuntimeError("fake: без реального ffmpeg")


def test_trim_log_tail_keeps_recent(tmp_path) -> None:
    path = str(tmp_path / "fanout.log")
    with open(path, "wb") as fh:
        fh.write(b"x" * 300_000)
    _trim_log_tail(path, 200 * 1024)
    assert os.path.getsize(path) <= 200 * 1024


def test_trim_log_tail_small_file_untouched(tmp_path) -> None:
    path = str(tmp_path / "fanout.log")
    with open(path, "wb") as fh:
        fh.write(b"error line\n" * 10)
    before = os.path.getsize(path)
    _trim_log_tail(path, 200 * 1024)
    assert os.path.getsize(path) == before


def test_trim_log_tail_missing_file_ok(tmp_path) -> None:
    _trim_log_tail(str(tmp_path / "nope.log"), 200 * 1024)  # не падает


def test_trim_resets_last_error_of_prev_session(tmp_path) -> None:
    """Главная цель обрезки: «continuing» прошлой сессии исчезает из last_error
    (в реальном сценарии спавна лог уже разросся за порог)."""
    path = str(tmp_path / "fanout.log")
    filler = b"x" * (201 * 1024) + b"\n"
    with open(path, "wb") as fh:
        fh.write(filler)
        fh.write(b"[tee @ 0x1] Slave muxer #1 failed: Connection timed out, continuing with 1/2 slaves.\n")
    _trim_log_tail(path, 200 * 1024)
    # строка «continuing» была в последних 200 КБ — здесь проверяем только,
    # что файл обрезан до хвоста; полный сценарий сброса — в worker-тесте ниже
    assert os.path.getsize(path) <= 200 * 1024 + 100


def test_trim_log_tail_preserves_last_line_intact(tmp_path) -> None:
    """Строка с \\n на границе не рвётся (тест на файле с нормальными строками)."""
    path = str(tmp_path / "fanout.log")
    with open(path, "wb") as fh:
        for _ in range(30_000):  # короткие строки, ~450 КБ
            fh.write(b"progress line padding\n")
        fh.write(b"IMPORTANT error line\n")
    _trim_log_tail(path, 200 * 1024)
    with open(path, "rb") as fh:
        content = fh.read()
    assert content.endswith(b"IMPORTANT error line\n")
    assert b"IMPORTANT" in content


def test_spawn_trims_prev_session_errors(tmp_path, monkeypatch) -> None:
    """Полный сценарий: FFmpegProcess.spawn() обрезает хвост прошлой сессии —
    «continuing» из старого лога не попадает в last_error нового процесса."""
    path = str(tmp_path / "fanout.log")
    # хвост крупнее 200 КБ, чтобы сработала обрезка; строка ошибки — в конце
    with open(path, "wb") as fh:
        fh.write(b"x" * (300 * 1024))
        fh.write(b"[tee] Slave muxer #1 failed: continuing with 1/2 slaves.\n")
    monkeypatch.setattr(worker_mod.asyncio, "create_subprocess_exec", _fail_exec)

    proc = FFmpegProcess("fanout", [], path)
    try:
        asyncio.run(proc.spawn())
    except RuntimeError:
        pass  # спавн фейковый — нам важна только обрезка лога до него
    fresh = FFmpegProcess("fanout", [], path)
    assert "continuing" not in fresh.last_error


def test_truncate_log_if_large_still_works(tmp_path) -> None:
    """truncate_log_if_large (дисковый лимит) не сломан соседством."""
    path = str(tmp_path / "big.log")
    with open(path, "wb") as fh:
        fh.write(b"z" * (2 * 1024 * 1024))
    assert truncate_log_if_large(path, 1024 * 1024) is True
    assert os.path.getsize(path) <= 1024 * 1024
