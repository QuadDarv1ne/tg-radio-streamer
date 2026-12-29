"""Фильтр шума ffmpeg в last_error: безвредные строки не должны попадать в /status."""

from __future__ import annotations

import pytest
import streamer.worker as worker_mod
from streamer.worker import FFmpegProcess


def _make_proc(tmp_path, lines: list[str]) -> FFmpegProcess:
    proc = FFmpegProcess("tg1", [], str(tmp_path / "tg1.log"))
    proc.log_path = str(tmp_path / "tg1.log")
    (tmp_path / "tg1.log").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return proc


def test_last_error_skips_thread_queue_noise(tmp_path) -> None:
    proc = _make_proc(
        tmp_path,
        [
            "frame= 100 fps= 10 q=-1.0 size=     256 time=00:00:10.00 bitrate= 20.9 kbits/s speed=0.5x",
            "[in#1/image2 @ 0x63af7c9b9b80] Thread message queue blocking; consider raising thread_queue_size",
        ],
    )
    assert proc.last_error == ""


def test_last_error_returns_real_error_after_noise(tmp_path) -> None:
    proc = _make_proc(
        tmp_path,
        [
            "[in#1/image2 @ 0x63af] Thread message queue blocking; consider raising the option",
            "rtmps://dc4-1.rtmp.t.me: Connection timed out",
        ],
    )
    assert "Connection timed out" in proc.last_error
    assert "Thread message queue" not in proc.last_error


def test_last_error_plain_error_line(tmp_path) -> None:
    proc = _make_proc(tmp_path, ["[tcp @ 0x1] Failed to connect to 91.108.9.3"])
    assert "Failed to connect" in proc.last_error


def test_last_error_empty_log(tmp_path) -> None:
    proc = _make_proc(tmp_path, [])
    assert proc.last_error == ""


@pytest.fixture
def _no_ffmpeg_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(worker_mod, "FFmpegProcess", FFmpegProcess)
